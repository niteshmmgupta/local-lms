# 📂 Put your courses here

Drop each course in **its own folder** inside this `courses/` directory. Sub-folders
become sections; any video file becomes a lesson. That's it — no config needed.

```
courses/
└── My First Course/
    ├── cover.jpg                 (optional – shown on the course card)
    ├── 1. Introduction/
    │   ├── 1. Welcome.mp4
    │   ├── 1. Welcome.vtt        (optional – captions for that video)
    │   └── 2. Overview.mp4
    └── 2. Getting Started/
        ├── 1. Setup.mp4
        └── 2. First Steps.mp4
```

**Tips**
- 🎬 Best formats for in-browser play: `.mp4`, `.webm`, `.m4v`, `.mov`.
- 🔢 Number folders/files (`1.`, `2.`, `10.`) to control the order.
- 🖼️ Add a `cover.jpg` / `cover.png` in a course folder for its card image.
- 💬 Captions: put `video.vtt` (or `video.en.vtt`) next to the video.

Your course files stay on your machine — this folder's contents are git-ignored,
so nothing here gets committed or uploaded.
