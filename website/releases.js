/* 自动生成：python scripts/update_website_release.py —— 请勿手改。
 * 官网离线兜底版本信息（GitHub Releases 不可达或未配置 githubOwner 时使用）。 */
window.HEARPARSE_RELEASE = {
  "schema": 1,
  "latest": {
    "version": "1.3.0",
    "date": "2026-12-17",
    "notes": "多仓库联查、跨会议记忆与本地 MCP 一键接入",
    "platforms": {
      "win": {
        "status": "available",
        "label": "Windows",
        "requirement": "Windows 10 1809+ / Windows 11 · x64",
        "assets": [
          {
            "kind": "setup",
            "name": "HearParse-1.3.0-win-x64-Setup.exe",
            "size": 227263027,
            "sha256": "506be44107afa996bdb8921524f6c35aece98241dd6ae43b743b4fb0d08f978d",
            "url": "../release/HearParse-1.3.0-win-x64-Setup.exe"
          },
          {
            "kind": "portable",
            "name": "HearParse-1.3.0-win-x64-portable.zip",
            "size": 251762316,
            "sha256": "47d545e89f1ed54b5ab2dfc7d29fba2ac1f7c706c8f3d41b5122d426ac74884c",
            "url": "../release/HearParse-1.3.0-win-x64-portable.zip"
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
