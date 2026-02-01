"""
Gmail Draft Creation Tool for CrewAI

This tool allows the Apollo agent to create draft replies in Gmail.
"""

import os
import base64
from email.mime.text import MIMEText
from typing import Type, Optional
from pydantic import BaseModel, Field
from crewai.tools import BaseTool
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


class GmailDraftInput(BaseModel):
    """Input schema for Gmail Draft Tool."""
    draft_body: str = Field(..., description="The email draft text to save in Gmail")
    original_email_id: str = Field(..., description="The ID of the original email to reply to")
    sender: str = Field(..., description="The email address of the original sender")
    subject: str = Field(..., description="The subject of the original email")


class GmailDraftTool(BaseTool):
    name: str = "create_gmail_draft"
    description: str = (
        "Creates a draft reply in Gmail. Use this tool when you have generated "
        "an email draft that should be saved in Gmail for the user to review and send. "
        "Do NOT use this tool if the action is 'NO ACTION'."
    )
    args_schema: Type[BaseModel] = GmailDraftInput
    
    def _run(
        self,
        draft_body: str,
        original_email_id: str,
        sender: str,
        subject: str
    ) -> str:
        """
        Create a draft reply in Gmail
        
        Args:
            draft_body: The email draft text
            original_email_id: ID of email to reply to
            sender: Original sender email address
            subject: Email subject
            
        Returns:
            Success or error message
        """
        try:
            # Get credentials
            token_path = os.getenv('GMAIL_TOKEN_PATH', 'token.json')
            
            if not os.path.exists(token_path):
                return "Error: Gmail authentication token not found. Please run the application first to authenticate."
            
            # Load credentials
            creds = Credentials.from_authorized_user_file(
                token_path,
                ['https://www.googleapis.com/auth/gmail.readonly',
                 'https://www.googleapis.com/auth/gmail.compose']
            )
            
            # Build Gmail service
            service = build('gmail', 'v1', credentials=creds)
            
            # Get the original message to fetch its threadId
            original_message = service.users().messages().get(
                userId='me',
                id=original_email_id,
                format='metadata',
                metadataHeaders=['Message-ID']
            ).execute()
            
            thread_id = original_message.get('threadId')
            
            # Get Message-ID for proper threading
            message_id_header = None
            for header in original_message.get('payload', {}).get('headers', []):
                if header['name'].lower() == 'message-id':
                    message_id_header = header['value']
                    break
            
            # Extract email address from sender (format: "Name <email@example.com>")
            if '<' in sender and '>' in sender:
                to_email = sender.split('<')[1].split('>')[0].strip()
            else:
                to_email = sender.strip()
            
            # Add "Re: " to subject if not already present
            if not subject.lower().startswith('re:'):
                reply_subject = f"Re: {subject}"
            else:
                reply_subject = subject
            
            # Create the email message
            message = MIMEText(draft_body)
            message['to'] = to_email
            message['subject'] = reply_subject
            
            # Add threading headers for proper reply threading
            if message_id_header:
                message['In-Reply-To'] = message_id_header
                message['References'] = message_id_header
            
            # Encode the message
            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')
            
            # Create draft with proper threadId
            draft_body_obj = {
                'message': {
                    'raw': raw_message,
                    'threadId': thread_id  # Use the actual thread ID from the original message
                }
            }
            
            # Create the draft
            draft = service.users().drafts().create(
                userId='me',
                body=draft_body_obj
            ).execute()
            
            draft_id = draft['id']
            return f"✓ Successfully created draft in Gmail (Draft ID: {draft_id}). The draft is ready for review in your Gmail Drafts folder."
            
        except HttpError as error:
            return f"✗ Gmail API error: {error}"
        except Exception as e:
            return f"✗ Error creating draft: {str(e)}"
