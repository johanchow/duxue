# 静态音素音频包放置说明

将合规录制/采购的 MP3 文件按 [manifest.json](manifest.json) 中的键名放入以下子目录即可生效（无需改代码）：

- `ipa/<id>.mp3`：48 个英语国际音标（例如 `ipa/i_long.mp3` 对应 `/iː/`）
- `pinyin/<id>.mp3`：63 个汉语拼音（小学语文标准呼读音，例如 `pinyin/b.mp3`、`pinyin/v.mp3` 对应 `ü`）
- `phonics/<id>.mp3`：44 个自然拼读音（26 字母短音 + 18 常见组合，例如 `phonics/sh.mp3`）

建议音频规格：单声道 MP3、44.1kHz 或 24kHz、64kbps，前后静音裁剪至 50ms 以内，单文件约 5–15KB。
