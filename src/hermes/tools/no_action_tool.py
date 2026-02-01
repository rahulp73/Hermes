"""
No Action Tool for CrewAI

This tool allows the Apollo agent to explicitly indicate when no action is needed.
"""

from typing import Type
from pydantic import BaseModel, Field
from crewai.tools import BaseTool


class NoActionInput(BaseModel):
    """Input schema for No Action Tool."""
    reason: str = Field(
        default="No action required",
        description="Optional reason for not taking action"
    )


class NoActionTool(BaseTool):
    name: str = "no_action"
    description: str = (
        "Use this tool when NO ACTION is needed (e.g., email doesn't require a reply, "
        "is spam, newsletter, or automated notification). This indicates that no draft "
        "should be created."
    )
    args_schema: Type[BaseModel] = NoActionInput
    
    def _run(self, reason: str = "No action required") -> str:
        """
        Indicate that no action is needed
        
        Args:
            reason: Optional reason for not taking action
            
        Returns:
            Confirmation message
        """
        return f"NO ACTION - {reason}"
