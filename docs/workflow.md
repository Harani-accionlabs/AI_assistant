# Technical workflow

```mermaid
flowchart LR
    U[You] --> A[Copilot agent]
    A <--> S[MCP server<br/>6 custom tools]
    T[Teams chats] --> E[Export flow] --> X[(OneDrive TeamsExports<br/>JSON files)]
    X --> S
    S -- confirmed request file --> C[(OneDrive MCPCommands)]
    C -- file created --> F[Calendar flow] --> O[Outlook all-day<br/>Out of office event]
    F --> M[Confirmation in Teams]
```

Reading: the export flow saves chats as JSON; the server parses them, finds unread messages from
`viewpoint.lastMessageReadDateTime`, ranks chats, and splits long chats into chunks; the agent writes the summary.
Calendar: the server validates dates, shows a preview, writes a request file only after `confirm=true`, and never
sends the same request twice; the calendar flow turns the file into an event.
