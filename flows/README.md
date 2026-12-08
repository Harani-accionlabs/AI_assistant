# Power Automate flows (they live in the cloud, so they are documented here)

Both flows use only standard connectors. Build each as its own flow. Do not add steps to the leave-approval flow.

## 1. Export Teams chats (Instant or Scheduled cloud flow)
1. Microsoft Teams, *Send a Microsoft Graph HTTP request*. Rename it `List chats`.
   Method `GET`, URL `https://graph.microsoft.com/v1.0/me/chats?$expand=members&$top=20`
2. *Apply to each* over `outputs('List_chats')?['body']?['value']`.
3. Inside the loop: *Send a Microsoft Graph HTTP request*, rename it `Get messages`.
   Method `GET`, URL `https://graph.microsoft.com/v1.0/me/chats/@{items('Apply_to_each')?['id']}/messages?$top=50`
   (if the chat id is rejected, wrap it in `uriComponent(...)`)
4. Inside the loop: OneDrive for Business *Create file*. Folder `/TeamsExports`, file name `@{guid()}.json`, content:
   `concat('{"exported_at":"', utcNow(), '","chat":', string(items('Apply_to_each')), ',"messages":', string(outputs('Get_messages')?['body']?['value']), '}')`
5. Sync `TeamsExports` to the PC (Always keep on this device) and set `TEAMS_EXPORT_DIR` to its local path.
   The server keeps the newest export of each chat. Delete old files now and then.

Test first: a flow with only step 1 and `?$top=1`. A 200 with chats and a `viewpoint` means reading chats works.

## 2. MCP - Block calendar (Automated cloud flow)
1. Trigger: OneDrive for Business *When a file is created*, folder `/MCPCommands`.
2. OneDrive *Get file content*, File = the trigger's File identifier.
3. *Parse JSON*, content `body('Get_file_content')` (if that fails: `base64ToString(body('Get_file_content')?['$content'])`). Schema:
```json
{"type":"object","properties":{"action":{"type":"string"},"start":{"type":"string"},"end":{"type":"string"},
"days":{"type":"integer"},"label":{"type":"string"},"show_as":{"type":"string"},
"request_id":{"type":"string"},"requested_at":{"type":"string"}}}
```
4. *Condition*: `action` equals `block_calendar`. In the Yes branch:
   - Outlook *Create event (V4)*: Subject = `label`; Start = `start` + `T00:00:00`; End = `addDays(end, 1, 'yyyy-MM-dd')` + `T00:00:00`; your time zone; Advanced: All day event = Yes, Show as = Out of office (Away).
   - Teams *Post message in a chat or channel* as Flow bot to yourself.
5. Set `OUTBOX_DIR` to the local path of the synced `MCPCommands` folder.

Test without the server: save this as `test.json` (type "All files" in Notepad) into `MCPCommands`:
```json
{"action":"block_calendar","start":"2026-12-08","end":"2026-12-11","label":"Out of office","show_as":"oof","request_id":"test1"}
```
To repeat a demo with the same dates, delete `state/sent.json`.
