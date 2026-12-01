import re
from distutils.version import LooseVersion

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request, Response
from fastapi.responses import HTMLResponse

from app.db import Session, crud, get_db
from app.dependencies import MGMA_NO_STORE_HEADERS, get_validated_sub, validate_dates
from app.models.user import SubscriptionUserResponse, UserResponse
from app.services.external_subscriptions import load_external_overlays_for_user
from app.services.subscription_rules import load_rules
from app.services.subscription_group_order import load_group_order
from app.services.subscription_links import record_client
from app.services.plan_groups import load_for_user as load_plan_groups
from app.services.cascades import CascadeError, resolve_for_user
from app.subscription.shadowrocket import ShadowrocketConversionError
from app.subscription.share import encode_title, generate_subscription
from app.templates import render_template
from config import (
    SUB_PROFILE_TITLE,
    SUB_SUPPORT_URL,
    SUB_UPDATE_INTERVAL,
    SUBSCRIPTION_PAGE_TEMPLATE,
    USE_CUSTOM_JSON_DEFAULT,
    USE_CUSTOM_JSON_FOR_HAPP,
    USE_CUSTOM_JSON_FOR_STREISAND,
    USE_CUSTOM_JSON_FOR_V2RAYN,
    USE_CUSTOM_JSON_FOR_V2RAYNG,
    XRAY_SUBSCRIPTION_PATH,
)

client_config = {
    "shadowrocket": {"config_format": "shadowrocket", "media_type": "text/yaml", "as_base64": False, "reverse": False},
    "clash-meta": {"config_format": "clash-meta", "media_type": "text/yaml", "as_base64": False, "reverse": False},
    "sing-box": {"config_format": "sing-box", "media_type": "application/json", "as_base64": False, "reverse": False},
    "clash": {"config_format": "clash", "media_type": "text/yaml", "as_base64": False, "reverse": False},
    "v2ray": {"config_format": "v2ray", "media_type": "text/plain", "as_base64": True, "reverse": False},
    "outline": {"config_format": "outline", "media_type": "application/json", "as_base64": False, "reverse": False},
    "v2ray-json": {"config_format": "v2ray-json", "media_type": "application/json", "as_base64": False,
                   "reverse": False}
}

router = APIRouter(tags=['Subscription'], prefix=f'/{XRAY_SUBSCRIPTION_PATH}')


def get_subscription_user_info(user: UserResponse) -> dict:
    """Retrieve user subscription information including upload, download, total data, and expiry."""
    return {
        "upload": 0,
        "download": user.used_traffic,
        "total": user.data_limit if user.data_limit is not None else 0,
        "expire": user.expire if user.expire is not None else 0,
    }


def build_subscription_response(
    user: UserResponse,
    user_agent: str = "",
    client_type: str | None = None,
    profile_url: str | None = None,
    ephemeral: bool = False,
    db: Session | None = None,
    user_id: int | None = None,
) -> Response:
    """Render one subscription response without leaking an MGMA token in headers."""
    response_headers = {
        "content-disposition": f'attachment; filename="{user.username}"',
        "support-url": SUB_SUPPORT_URL,
        "profile-title": encode_title(SUB_PROFILE_TITLE),
        "profile-update-interval": SUB_UPDATE_INTERVAL,
        "subscription-userinfo": "; ".join(
            f"{key}={val}"
            for key, val in get_subscription_user_info(user).items()
        ),
    }
    if profile_url:
        response_headers["profile-web-page-url"] = profile_url
    if ephemeral:
        response_headers.update({
            "cache-control": "private, no-store, max-age=0",
            "pragma": "no-cache",
            "expires": "0",
            "referrer-policy": "no-referrer",
            "x-robots-tag": "noindex, nofollow, noarchive",
        })

    def generate(config_format: str, *, as_base64: bool, reverse: bool) -> str:
        if config_format == "shadowrocket":
            response_headers["content-disposition"] = 'inline; filename="shadowrocket.yaml"'
        clash_overlay = None
        panel_rules = None
        panel_group_order = None
        plan_groups = None
        if config_format in {"clash", "clash-meta", "shadowrocket"} and db is not None and user_id is not None:
            try:
                sources = load_external_overlays_for_user(db, user_id)
                panel_rules = load_rules(db)
                panel_group_order = load_group_order(db)
                plan_groups = load_plan_groups(db, user_id)
            except Exception:
                # Public subscription responses must fail closed without
                # exposing encryption, database, source, or node details.
                raise HTTPException(
                    status_code=503,
                    detail="Subscription temporarily unavailable",
                ) from None
            if sources:
                clash_overlay = {
                    "sources": [
                        {
                            "id": source.source_id,
                            "group_name": source.group_name,
                            "nodes": list(source.nodes),
                        }
                        for source in sources
                    ]
                }
        try:
            cascade_nodes = resolve_for_user(db, user, config_format) if db is not None else None
            return generate_subscription(
                user=user,
                config_format=config_format,
                as_base64=as_base64,
                reverse=reverse,
                clash_overlay=clash_overlay,
                subscription_rules=panel_rules,
                subscription_group_order=panel_group_order,
                plan_group_members=plan_groups,
                cascade_nodes=cascade_nodes,
            )
        except CascadeError as exc:
            code = str(exc)
            raise HTTPException(status_code=422 if code == "cascade_requires_mihomo" else 503,
                                detail=code, headers=response_headers) from None
        except ShadowrocketConversionError as exc:
            raise HTTPException(status_code=422, detail=str(exc), headers=response_headers) from None

    if client_type:
        config = client_config[client_type]
        conf = generate(
            config["config_format"],
            as_base64=config["as_base64"],
            reverse=config["reverse"],
        )
        return Response(content=conf, media_type=config["media_type"], headers=response_headers)

    if re.match(r"^Shadowrocket", user_agent, flags=re.IGNORECASE):
        conf = generate("shadowrocket", as_base64=False, reverse=False)
        return Response(content=conf, media_type="text/yaml", headers=response_headers)

    if re.match(
        r"^(clash-verge|clash[-.]?meta|flclash|mihomo)",
        user_agent,
        flags=re.IGNORECASE,
    ):
        conf = generate("clash-meta", as_base64=False, reverse=False)
        return Response(content=conf, media_type="text/yaml", headers=response_headers)

    if re.match(r"^(clash|stash)", user_agent, flags=re.IGNORECASE):
        conf = generate("clash", as_base64=False, reverse=False)
        return Response(content=conf, media_type="text/yaml", headers=response_headers)

    if re.match(r'^(SFA|SFI|SFM|SFT|[Kk]aring|[Hh]iddify[Nn]ext)', user_agent):
        conf = generate("sing-box", as_base64=False, reverse=False)
        return Response(content=conf, media_type="application/json", headers=response_headers)

    if re.match(r'^(SS|SSR|SSD|SSS|Outline|Shadowsocks|SSconf)', user_agent):
        conf = generate("outline", as_base64=False, reverse=False)
        return Response(content=conf, media_type="application/json", headers=response_headers)

    if (USE_CUSTOM_JSON_DEFAULT or USE_CUSTOM_JSON_FOR_V2RAYN) and re.match(r'^v2rayN/(\d+\.\d+)', user_agent):
        version_str = re.match(r'^v2rayN/(\d+\.\d+)', user_agent).group(1)
        if LooseVersion(version_str) >= LooseVersion("6.40"):
            conf = generate("v2ray-json", as_base64=False, reverse=False)
            return Response(content=conf, media_type="application/json", headers=response_headers)
        conf = generate("v2ray", as_base64=True, reverse=False)
        return Response(content=conf, media_type="text/plain", headers=response_headers)

    if (USE_CUSTOM_JSON_DEFAULT or USE_CUSTOM_JSON_FOR_V2RAYNG) and re.match(r'^v2rayNG/(\d+\.\d+\.\d+)', user_agent):
        version_str = re.match(r'^v2rayNG/(\d+\.\d+\.\d+)', user_agent).group(1)
        if LooseVersion(version_str) >= LooseVersion("1.8.29"):
            conf = generate("v2ray-json", as_base64=False, reverse=False)
            return Response(content=conf, media_type="application/json", headers=response_headers)
        if LooseVersion(version_str) >= LooseVersion("1.8.18"):
            conf = generate("v2ray-json", as_base64=False, reverse=True)
            return Response(content=conf, media_type="application/json", headers=response_headers)
        conf = generate("v2ray", as_base64=True, reverse=False)
        return Response(content=conf, media_type="text/plain", headers=response_headers)

    if re.match(r'^[Ss]treisand', user_agent):
        if USE_CUSTOM_JSON_DEFAULT or USE_CUSTOM_JSON_FOR_STREISAND:
            conf = generate("v2ray-json", as_base64=False, reverse=False)
            return Response(content=conf, media_type="application/json", headers=response_headers)
        conf = generate("v2ray", as_base64=True, reverse=False)
        return Response(content=conf, media_type="text/plain", headers=response_headers)

    if (USE_CUSTOM_JSON_DEFAULT or USE_CUSTOM_JSON_FOR_HAPP) and re.match(r'^Happ/(\d+\.\d+\.\d+)', user_agent):
        version_str = re.match(r'^Happ/(\d+\.\d+\.\d+)', user_agent).group(1)
        if LooseVersion(version_str) >= LooseVersion("1.63.1"):
            conf = generate("v2ray-json", as_base64=False, reverse=False)
            return Response(content=conf, media_type="application/json", headers=response_headers)
        conf = generate("v2ray", as_base64=True, reverse=False)
        return Response(content=conf, media_type="text/plain", headers=response_headers)

    conf = generate("v2ray", as_base64=True, reverse=False)
    return Response(content=conf, media_type="text/plain", headers=response_headers)


def _is_mgma_authorized(request: Request) -> bool:
    return bool(getattr(request.state, "mgma_authorized", False))


def _subscription_snapshot(request: Request, dbuser) -> UserResponse:
    snapshot = getattr(request.state, "subscription_user_snapshot", None)
    return snapshot or UserResponse.model_validate(dbuser)


@router.get("/{subscription_token}/")
@router.get("/{subscription_token}", include_in_schema=False)
def user_subscription(
    request: Request,
    db: Session = Depends(get_db),
    dbuser: UserResponse = Depends(get_validated_sub),
    user_agent: str = Header(default="")
):
    """Provides a subscription link based on the user agent (Clash, V2Ray, etc.)."""
    user = _subscription_snapshot(request, dbuser)

    ephemeral = _is_mgma_authorized(request)
    accept_header = request.headers.get("Accept", "")
    if "text/html" in accept_header:
        return HTMLResponse(
            render_template(
                SUBSCRIPTION_PAGE_TEMPLATE,
                {"user": user}
            )
        )

    record_client(db, request, dbuser, user_agent)
    crud.update_user_sub(db, dbuser, user_agent)
    return build_subscription_response(
        user=user,
        user_agent=user_agent,
        profile_url=None if ephemeral else str(request.url),
        ephemeral=ephemeral,
        db=db,
        user_id=dbuser.id,
    )


@router.get("/{subscription_token}/info", response_model=SubscriptionUserResponse)
def user_subscription_info(
    request: Request,
    response: Response,
    dbuser: UserResponse = Depends(get_validated_sub),
):
    """Retrieves detailed information about the user's subscription."""
    if _is_mgma_authorized(request):
        response.headers.update(MGMA_NO_STORE_HEADERS)
    return _subscription_snapshot(request, dbuser)


@router.get("/{subscription_token}/usage")
def user_get_usage(
    request: Request,
    response: Response,
    dbuser: UserResponse = Depends(get_validated_sub),
    start: str = "",
    end: str = "",
    db: Session = Depends(get_db)
):
    """Fetches the usage statistics for the user within a specified date range."""
    start, end = validate_dates(start, end)

    usages = crud.get_user_usages(db, dbuser, start, end)

    if _is_mgma_authorized(request):
        response.headers.update(MGMA_NO_STORE_HEADERS)

    return {
        "usages": usages,
        "username": _subscription_snapshot(request, dbuser).username,
    }


@router.get("/{subscription_token}/{client_type}")
def user_subscription_with_client_type(
    request: Request,
    dbuser: UserResponse = Depends(get_validated_sub),
    client_type: str = Path(..., pattern="^(sing-box|clash-meta|clash|outline|v2ray|v2ray-json|shadowrocket)$"),
    db: Session = Depends(get_db),
    user_agent: str = Header(default="")
):
    """Provides a subscription link based on the specified client type (e.g., Clash, V2Ray)."""
    user = _subscription_snapshot(request, dbuser)

    ephemeral = _is_mgma_authorized(request)
    record_client(db, request, dbuser, user_agent, client_type)
    crud.update_user_sub(db, dbuser, user_agent)
    return build_subscription_response(
        user=user,
        user_agent=user_agent,
        client_type=client_type,
        profile_url=None if ephemeral else str(request.url),
        ephemeral=ephemeral,
        db=db,
        user_id=dbuser.id,
    )
