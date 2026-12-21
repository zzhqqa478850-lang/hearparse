/* 自动生成：python scripts/update_website_release.py —— 请勿手改。
 * 官网离线兜底版本信息（GitHub Releases 不可达或未配置 githubOwner 时使用）。 */
window.HEARPARSE_RELEASE = {
  "schema": 1,
  "latest": {
    "version": "1.4.1",
    "date": "2026-12-21",
    "notes": "加固桌面端更新通知：三级免限流检查链（官网 CDN → GitHub 重定向 → API）、6 小时周期复查、托盘与设置页手动检查入口及窄窗保留更新提示",
    "platforms": {
      "win": {
        "status": "available",
        "label": "Windows",
        "requirement": "Windows 10 1809+ / Windows 11 · x64",
        "assets": [
          {
            "kind": "setup",
            "name": "HearParse-1.4.1-win-x64-Setup.exe",
            "size": 227291109,
            "sha256": "2ebbf1c51a105faa572790b85f0bda0b87bdab6672a25d6caee22ce2b18bfcb3",
            "url": "../release/HearParse-1.4.1-win-x64-Setup.exe"
          },
          {
            "kind": "portable",
            "name": "HearParse-1.4.1-win-x64-portable.zip",
            "size": 251793557,
            "sha256": "159a1e96a8de3f54f968f69a20c6b546b6d285d0a5dbe318f0536f72c603c269",
            "url": "../release/HearParse-1.4.1-win-x64-portable.zip"
          }
        ]
      },
      "mac": {
        "status": "planned",
        "label": "macOS",
        "requirement": "Apple 芯片与 Intel · 后续规划中"
      },
      "linux": {
        "status": "planned",
        "label": "Linux",
        "requirement": "x64 · AppImage / deb · 规划中"
      }
    }
  }
};
