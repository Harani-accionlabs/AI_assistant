# Leave Assistant

An MCP server that knows your company's leave policy, plus an AI agent and a web page to use it.
Code does all the date and rule maths. The AI model only talks to the user, and it can only READ.

## Set up (Windows PowerShell, from the project folder)

    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements-chat.txt
    ollama pull qwen2.5:7b           # the local AI model (free)

## Always run things from the PROJECT folder (the one that contains `leave_assistant`)

    python -m unittest discover -s tests -t .      # the tests: should end with OK
    python try_client.py                           # tests the MCP server alone
    python try_agent.py                            # tests AI model + server together (slow on a CPU)
    python app.py                                  # starts the web page (same as: python -m leave_assistant.web)

Do NOT run files inside the `leave_assistant` folder directly (`python web.py` there fails with
"attempted relative import with no known parent package"). They are parts of a package. Files such as
`agent.py`, `llm.py` and `ui_actions.py` only define functions, so running them does nothing.
Do not rename the files in `leave_assistant`: the code imports them by name.

## Try the rules by hand

    python -m leave_assistant.cli --user alice set-user --name Alice --join-date 2024-03-04
    python -m leave_assistant.cli --user alice balance
    python -m leave_assistant.cli --user alice preview wellness "next friday"
    python -m leave_assistant.cli --user alice preview special "next monday" --days 5
    python -m leave_assistant.cli --user alice apply wellness "next friday" --reason "Family function"
    python -m leave_assistant.cli --user alice list

## What the AI model can and cannot do

It can read the policy, the signed-in person's balance and leaves, and preview a request (an end date or a
number of days). It cannot save, approve or cancel anything. Those steps are buttons on the Leave tab, and
plain requests like "save that leave" are answered immediately without the model.

## Edit before real use: config/policy.yaml

The values are SAMPLES. Check the leave year, weekend days, public holidays, restricted holidays, notice
days, whether "CL" belongs to Wellness Leave, and how Privilege Leave is earned.

## Before others use it

The "Signed in as" box on the web page is NOT real sign-in: anyone can type any name. Keep it on this
computer (the default) until company sign-in is added. Do not run the server as a shared HTTP service yet.
