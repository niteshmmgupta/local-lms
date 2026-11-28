# Courses

Place each course in its own folder inside this directory. Sub-folders become
sections, and video files become lessons. No configuration is required.

```
courses/
└── My First Course/
    ├── cover.jpg                 (optional: shown on the course card)
    ├── 1. Introduction/
    │   ├── 1. Welcome.mp4
    │   ├── 1. Welcome.vtt        (optional: captions for that video)
    │   └── 2. Overview.mp4
    └── 2. Getting Started/
        ├── 1. Setup.mp4
        └── 2. First Steps.mp4
```

Guidelines:

- Recommended formats for in-browser playback: `.mp4`, `.webm`, `.m4v`, `.mov`.
- Number folders and files (`1.`, `2.`, `10.`) to control their order.
- A `cover.jpg` or `cover.png` in a course folder is used as its card image.
- A `video.vtt` (or `video.en.vtt`) next to a video is offered as captions.

The contents of this folder are git-ignored, so your material stays on your
machine and is never committed.
