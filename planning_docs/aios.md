# In this project we create an agentic ai system that can perform various tasks based on interactions from the internet inspired by OpenClawd. The system is designed to be modular and extensible, allowing for easy integration of new capabilities and functionalities as needed. The architecture is based on a layered approach, with each layer responsible for specific aspects of the system's functionality. A GitHub context hub for context management and storage is also implemented, allowing for efficient organization and retrieval of information. The system is built using Python and various libraries and frameworks, including FastAPI, Celery, Redis, PostgreSQL, and Pydantic.

## Architecture overview
### Layer 1 - Scheduled deployment flows based on Caddy Proxy with Fast API Webhook Handler, Celery Workers (async), and Workflow Engine that verifies, persists, dispatchesm and returns resuklts immedately
### Server based using Docker Compose, Celery Beat Scheduler, Redis including Redis Queue (RQ), PostgreSQL, and Fast API
### Workflow Engine w/Events -> Nodes -> Result
#### Example of Scheduled Task
from celery.schedules import crontab

# Define when it runs
SCHEDULE = {
                    "generate-daily-report": {
                        "task": "generate_daily_report",
                        "schedule": crontab(hour=8, minute=0),
                     },
 }

# Define what is does
@celery_app.task(bane="generate_daily_reportg", max_retries=3)
def generate_daily_report(self):
    event = Event(data= {}, workflow_type="DAILY_REPORT")
    database.save(event)

result =. DailyReportWorkflow().rum()

event.status = "completed"
event.result = result
database.save(event)
### Layer - 2 Trigger-based using the same structure as Layer 1, but with an AI agent in the processing step
#### Message -> Verify -> Persist -> AI Agent (Pydantic AI LLM, or Claude Code SDK) -> Reply w/Result
#### git push main developer, GitHub Actions CI/CD, Auto-deploy Docker rebuild, and Slack/E-mail notify confirmation
#### Example of agent configuration
# Load the agent's identity + task instructions
SOUL = load_markdown("SOUL.md")              # who it is, how it thinks
INSTRUCTIONS = load_markdown("TASK.md") # What to do, rules

agent = Agent(
    model = "claude-sonnet",
    systems_prompt = SOUL + INSTRUCTIONS # Identity + instructions
    tools = [
         web_search,         # Quick facts
         database_query.    # Look up data
         delegate_task,       # spawn full workflow
     ],
     max_turns = 30,
     max_budget_usd = 5.00,
)

# Run with conversation history
result = await agent.run(
     message = incoming_text,
     message_history = load_history(user_id)
### Lightweight and fast Chat Agent (Claude SOnnet, Quicek Responses, Basic tool access) -> Delegates to Powerful and autonomous Task Agent(Claude Opus, $5 USD budget per task) -> Results Notification to User and Store in Context Hub for future reference
### Layer 3- GitHub repository with Context Hub with Files, Skills, and Identity
#### File structure layout based on markdown files for easy editing and updating by non-technical users, with clear separation of different types of information and resources. Files are version controlled and searchable.
0 - identity/ WHO - mission, goals, values
1-inbox/CAPTURE - unsorted ideas
2-areas/ONGOING - no end date
  content/YouTube, Projects, Learning
  products/Seminars, Courses
  clients/Consulting, Coaching, Relationships
3-projects/ACTIVE - specific deliverables and deadlines
4-knowledge/ REFERENCE - look up when needed
5-archive/ COMPLETED - completed, past work, and learnings
#### Use tiered copntext loading. Load only what you need: Scan first, Understand second, and Work third.
L0 - .abstract.md one line - What is in this folder? Scan and load if relevant, < 2000 tokens
L1 - .overview.md ¨50-200 lines - Strcture, status, workflwos, relationship
L2 - Full files, The actual content - Scripts, research, notes, data and resources. Only load when working
#### Inspired by "Open Viking" - ByteDance's open source context database for AI agents, Reduice token costs by ~90%.


