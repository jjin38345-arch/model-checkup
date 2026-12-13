# 模型检测 · Model Checkup

本地运行的大模型测试工具。填入 Base URL 和 API Key，一次跑完能力题、行为指纹、兼容性和测速，结果分项给出，不合成一个“IQ 分”。

[下载最新版](https://github.com/jjin38345-arch/model-checkup/releases/latest) · [快速上手](#快速上手) · [功能](#功能) · [反馈问题](https://github.com/jjin38345-arch/model-checkup/issues)

## 功能

- **常用四项一键测** —— 鹈鹕骑车动画、秦始皇复杂场景、模型行为指纹、经典糖果题
- **27 个测试项目** —— 推理、数学、幻觉、协议兼容、测速、SVG 绘图、看图、代码阅读、长上下文
- **行为指纹** —— 默认用 [Dubias](https://github.com/Ikaleio/dubias) 参考库（17 个模型家族、84 个模型），也可选 [ModelTrace](https://github.com/xqy2006/ModelTrace) 或两个都跑；多轮测试自动汇总一致率，可选分词器探测
- **作品直接看** —— SVG 图片和 HTML 动画在报告里直接展示，可人工打分，也可让另一个模型当裁判
- **失败一键重试** —— 只重跑失败的项目，已成功的不重复请求
- **多模型对比** —— 同一份报告横向比较，支持导出 JSON / CSV
- **密钥只存本地** —— API Key 加密保存在本机，不上传、不回显

## 截图

![开始测试](docs/images/start.png)

<p align="center"><img src="docs/images/report.png" alt="检测报告：鹈鹕动画、行为指纹、糖果题" width="520"></p>

## 快速上手

**Windows 免安装版**

1. 从 [Releases](https://github.com/jjin38345-arch/model-checkup/releases/latest) 下载 `ModelCheckup-x.y.z-windows-x64.zip`
2. 解压到**纯英文路径**（如 `D:\Tools\ModelCheckup`），双击 `ModelCheckup.exe`
3. 浏览器自动打开，设置口令 → 添加密钥 → 获取模型 → 开始测试

首次运行 Windows 可能提示“未知发布者”，点「更多信息 → 仍要运行」。数据保存在程序旁的 `data` 文件夹。

**Docker**

```sh
docker compose up -d --build
```

打开 <http://127.0.0.1:8789>。数据保存在命名卷 `model-bench_model_bench_data`。

## 声明

- 测试结果仅供参考。指纹排名和置信度只在参考库内比较，不是模型身份认证；库里没有的模型也可能被归到“最像”的候选（ModelTrace 会直接拒判）。分词器一致也不能证明身份。
- 测试题目会发送到你配置的模型服务，按该服务的规则计费。
- 只监听本机地址，没有遥测；请勿直接暴露到公网。

## 致谢

- [Ikaleio/dubias](https://github.com/Ikaleio/dubias)：默认指纹引擎、参考库与分词器探测算法（MIT）
- [xqy2006/ModelTrace](https://github.com/xqy2006/ModelTrace)：行为指纹引擎与指纹库（MIT）
- 功能设计参考了 CodexRadar、ModelTool、Hvoy AI，未使用其题库或检测算法

## 开发

构建、打包与目录说明见 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)。

## 许可证

[MIT](LICENSE)。原创题目和题图为 CC0-1.0；经典糖果题来自用户提供，不在 CC0 范围内。
