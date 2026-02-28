from crewai import Agent, Crew, Process, Task, LLM
from crewai.project import CrewBase, agent, crew, task
from hermes.tools.gmail_draft_tool import GmailDraftTool
from hermes.tools.no_action_tool import NoActionTool
from crewai.knowledge.source.csv_knowledge_source import CSVKnowledgeSource
from crewai.knowledge.source.json_knowledge_source import JSONKnowledgeSource
# If you want to run a snippet of code before or after the crew starts,
# you can use the @before_kickoff and @after_kickoff decorators
# https://docs.crewai.com/concepts/crews#example-crew-class-with-decorators

@CrewBase
class Hermes():
    """Hermes crew"""

    agents_config = './config/agents.yaml'
    tasks_config = './config/tasks.yaml'

    json_knowledge_source = JSONKnowledgeSource(
        file_paths=["user_details.json"]
    )

    csv_knowledge_source = CSVKnowledgeSource(
        file_paths=["timetable.csv"],
    )

    gemma = LLM(
        model="ollama/gemma3:4b",
        base_url="http://localhost:11434",
        stream=True,
        temperature=0.7,
    )

    # Learn more about YAML configuration files here:
    # Agents: https://docs.crewai.com/concepts/agents#yaml-configuration-recommended
    # Tasks: https://docs.crewai.com/concepts/tasks#yaml-configuration-recommended
    
    # If you would like to add tools to your agents, you can learn more about it here:
    # https://docs.crewai.com/concepts/agents#agent-tools
    @agent
    def Zeus(self) -> Agent:
        return Agent(
            config=self.agents_config['Zeus'], # type: ignore[index]
            llm=self.gemma,
            verbose=True,
            tools=[]
            # multimodal=True,
        )

    @agent
    def Athena(self) -> Agent:
        return Agent(
            config=self.agents_config['Athena'], # type: ignore[index]
            llm=self.gemma,
            verbose=True,
            tools=[],
            knowledge_sources=[self.json_knowledge_source, self.csv_knowledge_source],
            # multimodal=True,
        )

    @agent
    def Apollo(self) -> Agent:
        return Agent(
            config=self.agents_config['Apollo'], # type: ignore[index]
            llm=self.gemma,
            verbose=True,
            tools=[NoActionTool(), GmailDraftTool()],
            knowledge_sources=[self.json_knowledge_source],
            # multimodal=True,
        )

    # To learn more about structured task outputs,
    # task dependencies, and task callbacks, check out the documentation:
    # https://docs.crewai.com/concepts/tasks#overview-of-a-task
    @task
    def filter_task(self) -> Task:
        return Task(
            config=self.tasks_config['filter_task'], # type: ignore[index]
            agents=[self.Zeus]
        )

    @task
    def research_task(self) -> Task:
        return Task(
            config=self.tasks_config['research_task'], # type: ignore[index]
            agents=[self.Athena],
            context=[self.filter_task()]
        )

    @task
    def draft_task(self) -> Task:
        return Task(
            config=self.tasks_config['draft_task'], # type: ignore[index]
            agents=[self.Apollo],
            context=[self.research_task()]
        )

    @crew
    def crew(self) -> Crew:
        """Creates the Hermes crew"""
        # To learn how to add knowledge sources to your crew, check out the documentation:
        # https://docs.crewai.com/concepts/knowledge#what-is-knowledge

        return Crew(
            agents=self.agents, # Automatically created by the @agent decorator
            tasks=self.tasks, # Automatically created by the @task decorator
            process=Process.sequential,
            verbose=True,
            embedder={
                "provider": "ollama",
                "config": {
                    "model_name": "nomic-embed-text",
                    "url": "http://localhost:11434/api/embeddings",
                }
            }
        )