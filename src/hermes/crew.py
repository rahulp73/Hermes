from crewai import Agent, Crew, Process, Task, LLM
from crewai.project import CrewBase, agent, crew, task
from hermes.draft_history import get_embedder_config
from hermes.tools.gmail_draft_tool import GmailDraftTool
from hermes.tools.no_action_tool import NoActionTool
from hermes.tools.query_timetable_tool import QueryTimetableTool


@CrewBase
class Hermes():
    """Hermes crew"""

    # @CrewBase resolves these relative to the directory containing this file
    # (src/hermes/), so 'config/agents.yaml' correctly points to
    # src/hermes/config/agents.yaml regardless of the working directory.
    # The original './config/...' form breaks when CWD is the project root.
    agents_config = 'config/agents.yaml'
    tasks_config = 'config/tasks.yaml'

    # LLM holds no env-dependent secrets, so class-level is fine.
    gemini = LLM(
        model="openrouter/google/gemini-2.5-flash",
        stream=False,     # stream=True breaks CrewAI's tool-call JSON parsing
        temperature=0.2,  # Low temp needed for strict output format contracts
        max_tokens=2048,  # Strongly caps requested tokens to fit OpenRouter's 16k free tier allowance
    )

    # Knowledge sources and embedder_config are moved to properties so they
    # are instantiated lazily at runtime, after .env has been loaded, not at
    # import time. Class-level instantiation would run before any dotenv call
    # in main.py, meaning env vars (API keys, paths) would be missing.
    @property
    def embedder_config(self):
        return get_embedder_config()

    @agent
    def Zeus(self) -> Agent:
        return Agent(
            config=self.agents_config['Zeus'],
            llm=self.gemini,
            verbose=True,
            tools=[],
            allow_delegation=False,
        )

    @agent
    def Athena(self) -> Agent:
        return Agent(
            config=self.agents_config['Athena'],
            llm=self.gemini,
            verbose=True,
            tools=[QueryTimetableTool()],
            allow_delegation=False,
        )

    @agent
    def Apollo(self) -> Agent:
        return Agent(
            config=self.agents_config['Apollo'],
            llm=self.gemini,
            verbose=True,
            tools=[NoActionTool(), GmailDraftTool()],
            allow_delegation=False,
        )

    @task
    def filter_task(self) -> Task:
        return Task(
            config=self.tasks_config['filter_task'],
            agent=self.Zeus(),
        )

    @task
    def research_task(self) -> Task:
        # context= wired here in code; tasks.yaml has no 'context:' key to
        # avoid double-injection. @CrewBase caches @task methods, so
        # self.filter_task() returns the same Task instance, not a new one.
        return Task(
            config=self.tasks_config['research_task'],
            agent=self.Athena(),
            context=[self.filter_task()],
        )

    @task
    def draft_task(self) -> Task:
        # Same caching guarantee — self.filter_task() and self.research_task()
        # return the already-registered Task instances in self.tasks.
        return Task(
            config=self.tasks_config['draft_task'],
            agent=self.Apollo(),
            context=[self.filter_task(), self.research_task()],
        )

    @crew
    def crew(self) -> Crew:
        """Creates the Hermes crew"""
        return Crew(
            agents=self.agents,
            tasks=self.tasks,
            process=Process.sequential,
            verbose=True,
            max_rpm=10,
        )