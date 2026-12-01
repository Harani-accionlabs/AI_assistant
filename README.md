# Leave Assistant

A small MCP server that knows your company's leave policy. It checks leave requests, shows balances and
lists leaves. Code does all the date and rule maths; the AI model only talks to the user.

## Set up (Windows PowerShell)

    cd leave-assistant
    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements.txt

## Test it

    python -m unittest discover -s tests -t .       # should end with: OK (46 tests)
    python try_client.py                            # tests the real MCP server

## Try it by hand

    python -m leave_assistant.cli --user alice set-user --name Alice --join-date 2024-03-04
    python -m leave_assistant.cli --user alice balance
    python -m leave_assistant.cli --user alice preview wellness "next friday"
    python -m leave_assistant.cli --user alice apply wellness "next friday" --reason "Family function"
    python -m leave_assistant.cli --user alice list

## Run the server

    python -m leave_assistant.server                # for one user on this computer
Do not run it as a shared HTTP server until sign-in is added (see `current_user()` in `server.py`).

## Edit these before real use (config/policy.yaml)

The values in that file are SAMPLES. Check them against your company policy:
leave year start, weekend days, the public holiday list, restricted holidays, notice days,
whether "CL" is really part of Wellness Leave, and how Privilege Leave is earned.

## What the model can and cannot do

It can read the policy, read the signed-in person's balance and leaves, and preview a request.
It cannot save, approve or cancel anything. Those steps are done by code (the CLI now, the web page
and the approval step later).
