# 许可说明（Licensing Guide）

`Copyright © 2026 听析 HearParse（作者：马克杯温水）.`

听析（HearParse）采用 **Open-Core（开源核心 + 可选商业扩展）** 模式发布：

## 1. 社区版核心源码 — GNU AGPL v3.0

除下文单独说明的目录外，本公开仓库中的所有源代码与文档均基于 **GNU Affero General Public License v3.0（`AGPL-3.0`）** 开源，完整协议正文见 [LICENSE](LICENSE)。

简明要点（不替代 `AGPL-3.0` 正式英文条款）：
- **允许**：个人、团队与企业免费下载、使用、学习、修改和分发本软件。
- **Copyleft 传染性**：如果你修改了本软件并对外分发（包括重新打包 `.exe`），或者修改后通过网络向第三方提供托管服务，你必须依据 `AGPL-3.0` 向接收方 / 网络用户公开完整对应的源代码，并保留原始版权声明与许可文本。
- **无担保**：软件按“现状”（AS IS）提供，不附带任何明示或默示担保。

## 2. 未来商业 / 企业扩展目录（`ee/`）

为清晰隔离开源核心与后续商业化能力，项目在 `backend/extensions/` 中预留了标准扩展接口。未来若在独立发行分支或私有仓库中提供 `ee/` 目录（例如垂直商业场景包、外部文档平台同步器、托管模型网关、团队权限与审计等），`ee/` 目录下的代码受独立**专有商业许可协议**约束，**不适用**本仓库的 `AGPL-3.0` 授权。

## 3. 商业双协议授权（Commercial Dual Licensing）

如果贵团队或企业希望在**不履行 `AGPL-3.0` 源码公开义务**的前提下：
- 将听析集成、嵌入或二次开发进闭源商业产品；
- 去除/定制品牌并进行内部或对外商业分发；
- 获取定制场景开发或技术支持；

请联系作者获取商业授权：
- 邮箱：`19824372747@163.com`
- 主题建议：`[Commercial License] 听析 HearParse 商业授权咨询`

## 4. 贡献者许可协议（CLA）

为保障项目能够持续提供 `AGPL-3.0` 与商业双协议授权，所有合并到本仓库的外部 Pull Request 均需同意 [CLA.md](CLA.md)。贡献者仍保留其代码的原始著作权。

## 5. 商标与品牌声明

`AGPL-3.0` 仅授权源代码使用，**不授予商标或品牌使用许可**。「听析」「HearParse」名称、字标及官方图标归版权方 `听析 HearParse（作者：马克杯温水）` 所有。你可以自由 Fork 并按 `AGPL-3.0` 分发修改版本，但请更换明显的名称与图标，避免与官方版本产生混淆或暗示官方背书。

## 6. 第三方开源组件与离线语音模型

桌面端依赖的第三方运行库与离线语音识别模型权重（如 `SenseVoice-Small`）保留各自上游版权并遵循其独立协议，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

### English Summary

- **Public repository code** (everything outside `ee/`) is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**; see [LICENSE](LICENSE).
- **Future `ee/` enterprise/commercial extensions** (not included in this public repository) are governed by a separate proprietary commercial license.
- **Commercial dual licenses** without AGPL-3.0 copyleft obligations are available by contacting `19824372747@163.com`.
- **External contributions** require accepting the Contributor License Agreement in [CLA.md](CLA.md).
- **Trademarks** (`听析`, `HearParse`, official wordmark and icons) are not licensed under AGPL-3.0.
