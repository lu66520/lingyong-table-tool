# 第三方组件声明

LingYongTable 的源码与打包产物使用了以下第三方组件。各组件版权归各自作者所有，遵循其原始许可证。
本清单用于说明依赖关系；完整许可证文本请以各依赖包自带的 `LICENSE` / 元数据为准。

| 组件 | 用途 | 许可证（以包元数据为准） |
| --- | --- | --- |
| PySide6 / Qt for Python（Qt 6） | 桌面图形界面 | LGPL-3.0（PySide6）/ LGPL-3.0 或商业许可（Qt） |
| UnityPy | 读取 Unity 资源包、提取灵俑图标 Sprite | MIT |
| Pillow | 图像处理与 PNG 读写 | MIT-CMU（HPND） |
| pypinyin | 中文名转拼音，用于图标名匹配 | MIT |
| texture2ddecoder | Unity 纹理解码（UnityPy 依赖） | MIT |
| etcpak | ETC 纹理处理（UnityPy 依赖） | MIT |
| astc-encoder-py | ASTC 纹理处理（UnityPy 依赖） | MIT |
| lz4 | LZ4 解压 | BSD-2-Clause |
| brotli | Brotli 解压 | MIT |
| archspec | 架构识别（CPU 特性） | Apache-2.0 OR MIT |
| fmod_toolkit / pyfmodex | UnityPy 导入链路依赖（FMOD 音频） | MIT |
| PyInstaller（仅打包） | 打包为单文件 exe | GPL-2.0-or-later（附特别例外，允许分发打包后的程序） |

## 说明

- 打包后的 `LingYongTable.exe` 内含上述组件的二进制副本，用于单文件离线运行；源码仓库本身不包含这些组件。
- 本项目的代码以 MIT 许可证发布（见 `LICENSE`），不改变上述第三方组件的许可证。
- 若需再分发 exe，请保留本声明以及所附第三方许可证要求的信息；PySide6 遵循 LGPL-3.0，如对打包方式有额外合规要求，可改用动态链接方式或自行查阅 Qt 的许可条款。
