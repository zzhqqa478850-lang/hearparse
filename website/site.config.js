/*
 * 听析 HearParse 官网配置 —— 仓库名、联系邮箱与二维码均集中在这里管理。
 *
 *   githubOwner: 你的 GitHub 用户名或组织名（例如 "linzhou"）
 *   githubRepo : 仓库名（推荐 "hearparse"）
 *   contact    : 页脚与扫码弹窗显示的邮箱（优先反馈）及二维码卡片
 *
 * 留空 githubOwner 时，网站不会请求 GitHub，直接使用 releases.js 中的内置版本信息，
 * 下载按钮指向 releases.js 里的 url（本地预览时为 ../release/ 下的安装包）。
 */
window.HEARPARSE_SITE = {
  githubOwner: "zzhqqa478850-lang",
  githubRepo: "hearparse",
  // GitHub Releases 读取超时（毫秒），超时后自动回退到 releases.js
  releaseTimeoutMs: 4500,
  contact: {
    email: "19824372747@163.com",
    emailSubject: "[听析 HearParse 反馈]",
    qrs: [
      {
        id: "xiaohongshu",
        label: "小红书",
        name: "马克杯温水",
        handle: "801139436",
        handleLabel: "小红书号",
        hint: "打开小红书扫一扫关注动态或私信交流",
        image: "assets/qr/xiaohongshu.webp",
        alt: "小红书二维码：马克杯温水，小红书号 801139436"
      },
      {
        id: "wechat",
        label: "微信",
        name: "张鱼小丸子",
        handle: "",
        handleLabel: "",
        hint: "打开微信扫一扫添加作者交流或反馈",
        image: "assets/qr/wechat.webp",
        alt: "微信二维码：张鱼小丸子"
      }
    ]
  }
};
