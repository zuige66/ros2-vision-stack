#!/usr/bin/env bash
# 云服务器体检：决定「实时视频 + 安卓 App」这条路能开到什么画质。
# 用法（在云端服务器上跑，不要在本地跑）：bash server_check.sh
set -uo pipefail

say() { printf '\n\033[1m== %s ==\033[0m\n' "$1"; }
kv()  { printf '  %-22s %s\n' "$1" "$2"; }

say "1. 系统与硬件"
kv "内核" "$(uname -sr)"
kv "发行版" "$( (. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME") || echo 未知)"
kv "CPU 核数" "$(nproc)"
kv "CPU 型号" "$(awk -F: '/model name/{print $2;exit}' /proc/cpuinfo | sed 's/^ *//')"
kv "内存总量" "$(awk '/MemTotal/{printf "%.1f GB", $2/1048576}' /proc/meminfo)"
kv "可用内存" "$(awk '/MemAvailable/{printf "%.1f GB", $2/1048576}' /proc/meminfo)"
kv "磁盘 / 总量" "$(df -h / | awk 'NR==2{print $2}')"
kv "磁盘 / 可用" "$(df -h / | awk 'NR==2{print $4}')"

say "2. 网络与公网可达性"
PUB4=$(curl -s -m 8 https://4.ipw.cn 2>/dev/null || curl -s -m 8 https://ipv4.icanhazip.com 2>/dev/null | tr -d '\n')
PUB6=$(curl -s -m 6 https://6.ipw.cn 2>/dev/null || true)
kv "公网 IPv4" "${PUB4:-获取失败（检查出网）}"
kv "公网 IPv6" "${PUB6:-无}"
kv "默认路由网卡" "$(ip route show default 2>/dev/null | awk '{print $5; exit}')"
kv "内网 IPv4" "$(ip -4 addr show scope global 2>/dev/null | awk '/inet /{print $2; exit}')"

say "3. 出网延迟（决定家属端体感）"
for h in 223.5.5.5 119.29.29.29 114.114.114.114; do
  t=$(ping -c 3 -W 2 -q "$h" 2>/dev/null | awk -F'/' '/rtt|avg/{print $(NF-2)}')
  kv "ping $h" "${t:-不可达} ms"
done

say "4. 监听端口现状（避开冲突）"
ss -ltn 2>/dev/null | awk 'NR>1{print "  "$4}' | sort -u | head -20

say "5. 云厂商与带宽（脚本测不准，必须人工确认）"
kv "厂商线索" "$(dmidecode -s system-manufacturer 2>/dev/null || echo '需 root，跳过')"
cat <<'EOT'

  请到云控制台确认「公网带宽」这一项的数值（关键）：

    出网 >= 5 Mbps    -> 720p / 1.5 Mbps 单路可跑，还能加一路
    出网 3 - 4 Mbps   -> 480p / 800 kbps，勉强 720p 会卡
    出网 1 - 2 Mbps   -> 只能 360p，实时看护基本不可用
    按流量计费          -> 注意 100 GB/月 只够 720p 看 148 小时

  内存 2 GB 够用：转发/封装类服务（MediaMTX、frps）常驻仅 30~80 MB。
  但 2 GB 机器绝不能跑服务端转码，ffmpeg 软编会直接吃满 CPU。
EOT

say "6. 结论提示"
if [ -n "${PUB4:-}" ]; then
  echo "  有公网 IPv4 -> 可自建 MediaMTX 直接对手机提供 WebRTC，不必绕 frp。"
else
  echo "  无公网 IPv4 -> 需要 frp 反代或走 PaaS。"
fi
echo "  再跑一次带宽实测更稳：curl -sL https://bench.im/script/bench.sh | bash   或  iperf3 -c <就近节点>"
