# Mermaid and preview check

A page to try the Markdown preview: diagrams, links, anchors and the usual blocks.

Jump to: [Flowchart](#flowchart) · [Sequence](#sequence) · [State](#state) · [Broken diagram](#broken-diagram)

## Links

- Worktree file, opens as a tab: [README](../../README.md), [guidelines](../../GUIDELINES.md), [the server](../../editor/server.py)
- A folder up and out of the worktree, shown as plain text: [outside](../../../../outside.md)
- Web link, shown as plain text: [mermaid.js.org](https://mermaid.js.org)

## Flowchart

```mermaid
flowchart LR
    Browser[Browser UI] -->|X-Editor: 1| Server[server.py]
    Server --> API[api.py]
    API --> Services{Services}
    Services --> Git[git.py]
    Services --> Files[files.py]
    Services --> Render[markdown_render.py]
    Render -.->|nonce'd page| Frame[(Preview frame)]
    Frame -.->|postMessage path| Browser
```

## Sequence

```mermaid
sequenceDiagram
    actor You
    participant UI
    participant API
    participant Git
    You->>UI: close a diff tab
    UI->>API: GET /api/status
    API->>Git: git status --porcelain
    Git-->>API: " M README.md"
    API-->>UI: unstaged changes
    UI->>You: Stage README.md?
    You->>UI: Stage and close
    UI->>API: PUT /api/stage
    API->>Git: git add -- README.md
    UI->>UI: refresh the tree (green M)
```

## State

```mermaid
stateDiagram-v2
    [*] --> Clean
    Clean --> Modified: edit and save
    Modified --> Staged: stage on close
    Staged --> Modified: edit again
    Staged --> Clean: commit
```

## Class

```mermaid
classDiagram
    class Worktrees {
        +Path root
        +list names
        +refresh() list
    }
    class Page {
        +str html
        +str nonce
    }
    Worktrees <.. api : uses
    Page <.. api : returns
```

## Entity relationship

```mermaid
erDiagram
    WORKTREE ||--o{ FILE : holds
    FILE ||--o| CHANGE : has
    CHANGE {
        string code
        string path
    }
```

## Gantt

```mermaid
gantt
    title Editor
    dateFormat YYYY-MM-DD
    section Done
    v0.1 first version      :done, 2026-12-18, 2d
    v0.2 one tree, menus    :done, 2026-12-19, 1d
    section Now
    Staging, preview, Mermaid :active, 2026-12-19, 1d
```

## Pie

```mermaid
pie title Lines by layer (made up)
    "UI" : 45
    "API" : 15
    "Services" : 30
    "Tests" : 10
```

## Broken diagram

This one has a syntax error on purpose: the rest of the page must still render.

```mermaid
flowchart LR
    A --> 
```

## Plain blocks

> A quote, with **bold**, *italic* and `inline code`.

| Mark | Meaning | Colour |
|---|---|---|
| M | modified | yellow, green once staged |
| A | added | green |
| D | deleted | red, struck through |
| U | untracked | grey |

```python
def stage(repo: Path, relative: str) -> None:
    _run(repo, '--literal-pathspecs', 'add', '--', relative)
```

1. First
2. Second
   - nested
   - list

Press <kbd>Esc</kbd> to close a menu.

---

End of the page.
