# 按用户开启节点流量诊断

指定 Marzban 用户和复现时段后，节点会保存这一用户经它转发的 TCP、UDP 请求，
覆盖所有目的地。每个用户目录用数据库 ID 命名，每次采集单独写入 JSONL。
同一节点可同时采集多个用户，归属依据是 Xray 已认证的 `ID.用户名`。
采集目录及文件只允许节点运行账号访问。命令在节点本机执行。

## 准备节点

使用与节点当前内核版本一致的 Xray 源码。诊断补丁已适配
Xray `v26.10.21`，提交 `1b1647cd9ddf0abc34b981d4611fc03bcac1ca74`。
在 Linux 节点上选择实际架构，把诊断目录指向节点已挂载的持久卷。
同一宿主的每个 Xray 实例使用独立目录。

```bash
GOOS=linux GOARCH=amd64 python3 scripts/connection_observer/build.py \
  --source /tmp/marzban-xray-observer-source \
  --output /tmp/marzban-xray-diagnostics \
  --traffic-diagnostics-dir /var/lib/marzban-node/traffic-diagnostics
```

面板本机的核心可选择 `/var/lib/marzban/traffic-diagnostics`，调用下文命令时
在子命令前加 `--directory /var/lib/marzban/traffic-diagnostics`。
独立运行 Xray 时也可用 `MARZBAN_TRAFFIC_DIAGNOSTICS_DIR` 指定绝对路径。
某些启动器只传递固定的环境变量，构建时指定持久目录可以覆盖这种部署方式。

确认节点实际执行的内核路径和持久卷，把 `traffic_diagnostics.py` 放到节点上。
按现有发布流程验证配置并安装采集内核。内核启动后，只有显式开启采集的用户会写诊断日志。
[采集内核部署说明](HOST-CONNECTIONS.zh-CN.md#构建主机侧采集内核)

## 开始、停止与导出

在节点上以 Xray 的运行账号执行下面的命令。示例用户的数据库 ID 为 `7`，
用户名为 `alice`，在 Xray 入站里显示为 `7.alice`。
在面板所在主机运行 `marzban cli user list -u alice` 可以查到 ID。
默认记录 30 分钟，单次最多 128 MiB。时长允许 1 到 60 分钟，容量允许 1 到 512 MiB。

```bash
python3 traffic_diagnostics.py start 7.alice --node HY03 --minutes 30
python3 traffic_diagnostics.py status 7.alice
python3 traffic_diagnostics.py stop 7.alice
python3 traffic_diagnostics.py export 7.alice --output 7.alice.HY03.jsonl
```

`start` 返回 `recording` 后开始复现。到期自动结束，提前停止时等状态显示
`stopped`。达到容量上限会结束并在文件里写 `size_limit`，已写入的记录会保留。
节点进程在窗口内重启会继续写同一个文件，并追加 `capture_resumed`，
可用这一行与重启前的最后一行确认采集断点。面板和节点之间的连接不参与文件写入。

原始文件在 `<诊断目录>/<用户 ID>/<采集 ID>.jsonl`。命令可导出该身份的所有采集。
同一用户在多台节点复现时，分别以节点名开启采集。将各节点的私有归档目录复制到分析机后，
用同一个命令导出，保留每行的 `node` 和 UTC 时间供关联。

```bash
python3 traffic_diagnostics.py export 7.alice \
  --from-directory /srv/private-captures/US02 \
  --from-directory /srv/private-captures/HY03 \
  --output 7.alice.jsonl
```

## 在管理台分析

打开「服务主机 → 流量诊断」。超级管理员可通过「选择归档」读取面板已挂载的
采集目录，也可用「导入 JSONL」一次打开多台节点导出的文件。导入的本地文件在浏览器中
分析，离开页面后释放。重复打开同一份采集不会重复计入连接。

面板默认读取 `/var/lib/marzban/traffic-diagnostics`。需要在页面直接选择其他节点的
归档时，将对应目录只读挂载到面板实例，或将归档复制到面板可读取的持久卷。目录结构沿用
`<目录>/<用户 ID>/<采集 ID>.jsonl`。在面板环境中以冒号分隔配置目录，例如：

```dotenv
TRAFFIC_DIAGNOSTICS_ARCHIVE_DIRS=/var/lib/marzban/traffic-diagnostics:/srv/captures/HY03
```

按用户、节点、应用线索、TCP/UDP、时间或结果筛选，支持搜索目标地址或端口，以及按时间、
目标、拨号耗时排序。使用「详情」查看同一次请求下的入站、出站、规则、拨号和 UDP
收发记录。应用线索基于请求或路由目标的已知域名，例如 `im.qq.com` 标为「疑似 QQ」。
其他腾讯共享域名显示为「腾讯相关服务」，纯 IP 目标且无域名线索时显示为「未识别」。

「导出 Excel」导出当前筛选和排序下的全部匹配连接，包含「连接汇总」和「事件明细」两个
工作表。时间筛选采用浏览器所在时区，Excel 保留 UTC 原始时间以便对照多台节点。

## 用日志定位 QQ 转圈

| 事件 | 可核对的信息 |
| --- | --- |
| `request` | 入口客户端地址、原始域名或 IP 和端口、TCP/UDP、入站和出站。规则配置了 `ruleTag` 时记录命中的规则名。嗅探改变路由目标时附带该目标。 |
| `dial` | 当前节点发起的实际拨号、本地和远端套接字、IPv4/IPv6、拨号耗时、可归类的失败。通过 `request_id` 对齐同一次请求。 |
| `outbound_error` | Xray 上报的出站错误，例如 DNS 解析失败、UDP/443 被 XUDP 设置拒绝、出口规则阻断。可能有后续回退或重试。 |
| `udp_send`、`udp_reply` | Freedom 出站对 UDP 目标的发送与回包证据、实测远端和该报文的字节数。首个事件和后续目标、回包来源或结果的变化均写入，适用于同一 UDP 会话里的多个目标。 |

请用户在同一设备上记下转圈的准确时间和所选节点。将该时段的客户端 TUN 连接和 DNS 日志
与节点日志对齐，看客户端的命中规则和出站。如果客户端选了 `DIRECT` 或流量停在本机
DNS、TUN，节点看不到这一段。客户端选了代理且节点收到了请求时，可继续查出口、
拨号失败或 UDP 发送后是否有回包。UDP 的 `socket_opened` 只确认套接字创建，
实际回包以 `udp_reply` 为准。两端各留一份开启 TUN 转圈与恢复正常时的记录，
就能缩小排查范围。

请让复现连接在采集开始后重新建立。已有连接、无已认证用户的握手失败、外部节点和
级联下一跳需要各自的观测数据。日志保存连接元数据，不含 QQ 聊天正文、订阅链接或账号凭据。
