# 照片拼贴短视频

多张照片 → 一支 ins 风拼贴的 3 秒动态短片。

一张照片铺满画面当背景，其余照片做成白边小卡错落叠放，叠加手绘涂鸦、手写英文和镜头雨滴，配上弹入、漂浮、背景推近等实况相机效果，导出 mp4 + 封面图。

## 效果

| 环节 | 说明 |
| --- | --- |
| 背景 | 照片裁切填满，轻微模糊 + 上下边缘渐变压暗 + 暗角 |
| 拼贴 | N 张白边卡片（宝丽来风），按数量自动排布 |
| 涂鸦 | 白色马克笔线稿：爱心、星星、闪光、波浪、箭头、小云朵，逐笔画出 |
| 文字 | 手写英文标题 + 副标 + 日期戳 + 中文文案，逐字出现 |
| 动效 | 卡片依次弹入、持续漂浮、背景缓慢推近、镜头雨滴、胶片颗粒 |

## 安装

```bash
git clone https://github.com/xxc12100-cyber/photo-collage-live-video.git
```

依赖：

```bash
pip install pillow numpy
# 另需系统安装 ffmpeg
```

## 用法

```bash
python3 scripts/make_collage_video.py \
  --images a.jpg b.jpg c.jpg d.jpg e.jpg \
  --bg-index 3 \
  --out ./december_collage.mp4 \
  --title "December" --subtitle "little moments" \
  --date "12 / 2026" --cjk "十二月的温柔碎片" --tag "no.12"
```

也可以直接丢一个目录：

```bash
python3 scripts/make_collage_video.py --images ./photos --out ./collage.mp4
```

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--images` | 必填 | 多张图片路径，或一个目录 |
| `--out` | 必填 | 输出 mp4 路径 |
| `--bg-index` | `0` | 用第几张当背景（从 0 开始） |
| `--bg-image` | 无 | 直接指定背景图，优先级最高 |
| `--auto-bg` | 关 | 自动挑竖向比例和饱和度最优的一张当背景 |
| `--title` | `December` | 主标题，手写字体 |
| `--subtitle` | `little moments` | 副标题 |
| `--date` | `12 / 2026` | 左上日期戳 |
| `--cjk` | 空 | 底部中文文案 |
| `--tag` | 空 | 右下角编号 |
| `--ratio` | `3:4` | 支持 `9:16`、`1:1` |
| `--height` | `1440` | 高度，宽度按比例自动算 |
| `--duration` | `3.0` | 时长秒 |
| `--fps` | `30` | 帧率 |
| `--zoom` | `0.055` | 背景推近幅度 |
| `--crf` | `20` | x264 质量 |
| `--no-doodle` | 关 | 去掉涂鸦 |
| `--no-rain` | 关 | 去掉雨滴 |
| `--seed` | `1212` | 随机种子，控制涂鸦与雨滴布局 |

## 版式自适应

| 照片数 | 排布 |
| --- | --- |
| 2 | 对角两张 |
| 3 | 上二下一 |
| 4 | 四角 |
| 5 | 四角 + 底部中间 |
| 6+ | 四角 + 依次补位 |

中部固定留出一条横带放标题，卡片不会压住文字。

## 输出

- `xxx.mp4` — 1080×1440 / 30fps / h264 / 3 秒
- `xxx_cover.jpg` — 最后一帧封面

## 许可

MIT License
