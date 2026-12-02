#!/usr/bin/env bash
# 修 "apt 下载 .deb 返回 403 Forbidden [IP: 127.0.0.1 10808]"
#
# 症状：apt update 能下 InRelease（几十 MB 也很快），但装包时每个 .deb 都 403，
#       报错里带 [IP: 127.0.0.1 10808]。
# 原因：WSL 的 mirrored 网络模式把 Windows 的系统代理映射了进来，
#       apt 的流量走了 127.0.0.1:10808 那个本地代理（Clash/V2Ray 一类），
#       代理把 .deb 请求拦掉了。同一个代理也是 winget 报
#       0x80072f7d / InternetOpenUrl failed 的原因。
# 解法：国内镜像本来就不需要代理，直接给它开 DIRECT 直连，其余保持不动。
#
#   bash scripts/wsl/06_fix_apt_proxy.sh
set -euo pipefail

echo "== 当前的代理来源 =="
found=0
while IFS= read -r line; do
    [ -n "$line" ] && { echo "  [环境变量] $line"; found=1; }
done < <(env | grep -iE '^(http|https|all|no)_proxy=' || true)

if apt-config dump 2>/dev/null | grep -qi 'proxy'; then
    echo "  [apt 配置]"
    apt-config dump 2>/dev/null | grep -i 'proxy' | sed 's/^/    /'
    found=1
fi

if grep -rlsi 'Proxy' /etc/apt/apt.conf.d/ 2>/dev/null | grep -q .; then
    echo "  [apt.conf.d 里的文件]"
    grep -rlsi 'Proxy' /etc/apt/apt.conf.d/ 2>/dev/null | sed 's/^/    /'
    found=1
fi

[ "$found" = "0" ] && echo "  没发现代理配置（那 403 可能来自别的中间设备）"

echo
echo "== 给国内镜像开直连 =="
# 逐主机 DIRECT 优先于全局 Proxy 设置，所以不用动别的文件
sudo tee /etc/apt/apt.conf.d/99-mirror-direct > /dev/null <<'EOF'
// 由 usb-cam-link/scripts/wsl/06_fix_apt_proxy.sh 生成
// 国内镜像直连，绕开会给 .deb 返回 403 的本地代理
Acquire::http::Proxy::mirrors.tuna.tsinghua.edu.cn "DIRECT";
Acquire::https::Proxy::mirrors.tuna.tsinghua.edu.cn "DIRECT";
Acquire::http::Proxy::mirrors.aliyun.com "DIRECT";
Acquire::https::Proxy::mirrors.aliyun.com "DIRECT";
Acquire::http::Proxy::mirrors.ustc.edu.cn "DIRECT";
Acquire::https::Proxy::mirrors.ustc.edu.cn "DIRECT";
Acquire::http::Proxy::archive.ubuntu.com "DIRECT";
Acquire::https::Proxy::archive.ubuntu.com "DIRECT";
Acquire::http::Proxy::security.ubuntu.com "DIRECT";
Acquire::https::Proxy::security.ubuntu.com "DIRECT";
// 有些代理扛不住 apt 的并发连接，关掉流水线更稳
Acquire::http::Pipeline-Depth "0";
EOF
echo "  已写入 /etc/apt/apt.conf.d/99-mirror-direct"

echo
echo "== 刷新索引 =="
sudo apt-get update -o Acquire::Retries=2

echo
echo "== 试下载一个 .deb 验证（不安装）=="
TMPD="$(mktemp -d)"
if (cd "$TMPD" && apt-get download libjsoncpp25 2>&1 | tail -3); then
    if ls "$TMPD"/*.deb > /dev/null 2>&1; then
        echo "  成功：$(ls -lh "$TMPD"/*.deb | awk '{print $9, $5}')"
    else
        echo "  没有拿到 .deb，仍然有问题"
    fi
else
    echo "  下载失败"
fi
rm -rf "$TMPD"

cat <<'EOF'

------------------------------------------------------------
如果这里下载成功了，回到安装流程继续：

    bash scripts/wsl/00_install_ros_humble.sh

如果还是 403，说明代理不是通过 apt 配置生效的，而是环境变量。
临时清掉再装（只对当前终端有效）：

    unset http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY
    bash scripts/wsl/00_install_ros_humble.sh

还不行就换个镜像：

    bash scripts/wsl/00_install_ros_humble.sh --mirror aliyun
    bash scripts/wsl/00_install_ros_humble.sh --mirror ustc
------------------------------------------------------------
EOF
