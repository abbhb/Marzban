import {
  Badge,
  Box,
  Button,
  Flex,
  Grid,
  Heading,
  Progress,
  Text,
  VStack,
} from "@chakra-ui/react";
import dayjs from "dayjs";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { formatBytes } from "utils/formatByte";
import { usePortalContext } from "./PortalLayout";

export const PortalOverview = () => {
  const { me } = usePortalContext();
  const { t } = useTranslation();
  const { subscription, usage } = me;
  const pending = usage.status === "on_hold";
  const active = usage.status === "active";
  const canManageLinks = active || pending;
  const hasSubscription = Boolean(subscription || usage.status);
  const limit = usage.status
    ? usage.data_limit ?? 0
    : subscription?.data_limit ?? 0;
  const remaining = Math.max(0, limit - usage.used_traffic);
  const expiresAt = usage.expire
    ? dayjs.unix(usage.expire)
    : subscription && dayjs(subscription.expires_at);

  return (
    <Grid
      templateColumns={{
        base: "minmax(0, 1fr)",
        xl: "minmax(0, 2fr) minmax(240px, 1fr)",
      }}
      gap="5"
      alignItems="start"
    >
      <VStack
        as="section"
        align="stretch"
        layerStyle="portalPanel"
        spacing="5"
        p={{ base: 5, md: 7 }}
        minW="0"
      >
        <Flex justify="space-between" align="start" gap="3" wrap="wrap">
          <Box minW="0">
            {subscription && (
              <Text mb="1" color="fg.muted" fontSize="sm">
                {t("portal.currentPlan")}
              </Text>
            )}
            <Heading as="h2" size="lg" overflowWrap="anywhere">
              {subscription?.plan_name ||
                t(hasSubscription ? "portal.dashboardTitle" : "portal.noPlan")}
            </Heading>
          </Box>
          {usage.status && (
            <Badge
              colorScheme={active ? "green" : pending ? "blue" : "orange"}
              rounded="full"
              px="3"
              py="1"
            >
              {t(pending ? "portal.pendingConnection" : "status." + usage.status)}
            </Badge>
          )}
        </Flex>

        {hasSubscription ? (
          <>
            <Grid
              as="dl"
              templateColumns="repeat(2, minmax(0, 1fr))"
              gap={{ base: 3, md: 6 }}
              p={{ base: 4, md: 5 }}
              bg="portal.inset"
              rounded="control"
            >
              <Box>
                <Text as="dt" color="fg.muted" fontSize="sm">
                  {t("portal.remainingTraffic")}
                </Text>
                <Text
                  as="dd"
                  fontSize={{ base: "xl", md: "2xl" }}
                  fontWeight="750"
                  sx={{ fontVariantNumeric: "tabular-nums" }}
                  overflowWrap="anywhere"
                >
                  {limit ? formatBytes(remaining) : t("portal.unlimited")}
                </Text>
              </Box>
              {!pending && expiresAt && (
                <Box>
                  <Text as="dt" color="fg.muted" fontSize="sm">
                    {t("portal.expiresAt")}
                  </Text>
                  <Text
                    as="dd"
                    fontSize={{ base: "xl", md: "2xl" }}
                    fontWeight="750"
                    sx={{ fontVariantNumeric: "tabular-nums" }}
                    overflowWrap="anywhere"
                  >
                    {expiresAt.format("YYYY-MM-DD")}
                  </Text>
                </Box>
              )}
            </Grid>

            <Box>
              <Flex justify="space-between" align="baseline" wrap="wrap" gap="2">
                <Text fontSize="sm" color="fg.muted">
                  {t("portal.trafficUsage")}
                </Text>
                <Text fontWeight="600" sx={{ fontVariantNumeric: "tabular-nums" }}>
                  {formatBytes(usage.used_traffic)}
                  {limit > 0 && <> / {formatBytes(limit)}</>}
                </Text>
              </Flex>
              {limit > 0 && (
                <Progress
                  aria-label={t("portal.trafficUsage")}
                  value={Math.min(100, (usage.used_traffic / limit) * 100)}
                  colorScheme="primary"
                  rounded="full"
                  bg="surface.track"
                  h="2"
                  mt="2"
                />
              )}
              <Text mt="2" fontSize="sm" color="fg.muted">
                {t("portal.lifetimeUsage")}{" "}
                {formatBytes(usage.lifetime_used_traffic)}
              </Text>
            </Box>

            {pending && (
              <Text color="fg.muted">{t("portal.overviewSubtitleOnHold")}</Text>
            )}
          </>
        ) : (
          <Text color="fg.muted">{t("portal.overviewSubtitleEmpty")}</Text>
        )}

        <Flex gap="3" wrap="wrap">
          <Button
            as={Link}
            to={canManageLinks ? "/portal/access" : "/portal/plans"}
            colorScheme="primary"
            minH="11"
          >
            {t(canManageLinks ? "portal.getMgma" : "portal.browsePlans")}
          </Button>
          {hasSubscription && (
            <Button
              as={Link}
              to={canManageLinks ? "/portal/plans" : "/portal/access"}
              variant="outline"
              minH="11"
            >
              {t(canManageLinks ? "portal.browsePlans" : "portal.getMgma")}
            </Button>
          )}
        </Flex>
      </VStack>

      <VStack
        as="section"
        align="stretch"
        layerStyle="portalPanel"
        spacing="3"
        p={{ base: 5, md: 6 }}
      >
        <Heading as="h2" size="sm" color="fg.muted">
          {t("portal.walletBalance")}
        </Heading>
        <Text
          fontSize="3xl"
          fontWeight="750"
          sx={{ fontVariantNumeric: "tabular-nums" }}
          overflowWrap="anywhere"
        >
          ¥{(me.wallet_balance_minor / 100).toFixed(2)}
        </Text>
        <Button
          as={Link}
          to="/portal/wallet"
          variant="outline"
          alignSelf="start"
          minH="11"
        >
          {t("portal.walletTitle")}
        </Button>
      </VStack>
    </Grid>
  );
};
