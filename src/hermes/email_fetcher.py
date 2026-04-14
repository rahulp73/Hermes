"""
Gmail Email Fetcher using LangChain GmailToolkit

This module handles fetching emails from Gmail using LangChain's Gmail integration,
parsing HTML content, and tracking processed emails.
"""

import os
import re
from typing import List, Dict, Optional
from pathlib import Path
from bs4 import BeautifulSoup
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import base64
from email.mime.text import MIMEText


# Gmail API scopes
SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
    'https://www.googleapis.com/auth/gmail.compose'
]


class GmailFetcher:
    """Fetch and parse emails from Gmail using Google API"""
    
    def __init__(self, credentials_path: str = "credentials.json", token_path: str = "token.json"):
        """
        Initialize Gmail fetcher
        
        Args:
            credentials_path: Path to OAuth credentials JSON file
            token_path: Path to store/load OAuth token
        """
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.service = None
        self.tracking_file = Path("last_processed_email.txt")
        
    def authenticate(self):
        """Authenticate with Gmail API using OAuth"""
        creds = None
        
        # Load existing token if available
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)
        
        # If no valid credentials, let user log in
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not os.path.exists(self.credentials_path):
                    raise FileNotFoundError(
                        f"Credentials file not found: {self.credentials_path}\n"
                        "Please download OAuth credentials from Google Cloud Console"
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    self.credentials_path, SCOPES)
                creds = flow.run_local_server(port=0)
            
            # Save credentials for next run
            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())
        
        self.service = build('gmail', 'v1', credentials=creds)
        
    def html_to_text(self, html_content: str) -> str:
        """
        Convert HTML email content to plain text
        
        Args:
            html_content: HTML string
            
        Returns:
            Plain text content
        """
        soup = BeautifulSoup(html_content, 'lxml')
        
        # Remove script and style elements
        for script in soup(["script", "style"]):
            script.decompose()
        
        # Get text and clean up whitespace
        text = soup.get_text()
        lines = (line.strip() for line in text.splitlines())
        chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
        text = '\n'.join(chunk for chunk in chunks if chunk)
        
        return text
    
    def get_last_processed_id(self) -> Optional[str]:
        """Get the ID of the last processed email"""
        if self.tracking_file.exists():
            return self.tracking_file.read_text().strip()
        return None
    
    def update_last_processed_id(self, email_id: str):
        """Update the tracking file with the latest processed email ID"""
        self.tracking_file.write_text(email_id)
    
    def parse_email_body(self, payload) -> str:
        """
        Extract email body from message payload
        
        Args:
            payload: Gmail message payload
            
        Returns:
            Email body as plain text
        """
        body = ""
        
        if 'parts' in payload:
            # Multipart message
            for part in payload['parts']:
                if part['mimeType'] == 'text/plain':
                    data = part['body'].get('data', '')
                    if data:
                        body = base64.urlsafe_b64decode(data).decode('utf-8')
                        break
                elif part['mimeType'] == 'text/html':
                    data = part['body'].get('data', '')
                    if data:
                        html_content = base64.urlsafe_b64decode(data).decode('utf-8')
                        body = self.html_to_text(html_content)
        else:
            # Simple message
            data = payload['body'].get('data', '')
            if data:
                content = base64.urlsafe_b64decode(data).decode('utf-8')
                if payload['mimeType'] == 'text/html':
                    body = self.html_to_text(content)
                else:
                    body = content
        
        return body
    
    def get_header_value(self, headers: List[Dict], name: str) -> str:
        """Extract header value by name"""
        for header in headers:
            if header['name'].lower() == name.lower():
                return header['value']
        return ""

    def extract_email_address(self, sender: str) -> str:
        """Extract a lowercase email address from the From header."""
        match = re.search(r'<([^>]+)>', sender or '')
        if match:
            return match.group(1).strip().lower()
        return (sender or '').strip().lower()
    
    def fetch_new_emails(self, max_results: int = 10) -> List[Dict[str, str]]:
        """
        Fetch new unprocessed emails from Gmail
        
        Args:
            max_results: Maximum number of emails to fetch
            
        Returns:
            List of email dictionaries with sender, subject, and body
        """
        if not self.service:
            self.authenticate()
        
        try:
            # Get last processed email ID
            last_id = self.get_last_processed_id()
            
            # Build query - always fetch only unread emails with optional category filter
            query_parts = ["is:unread"]
            
            # Add category filter from environment variable
            # Options: primary, social, promotions, updates, forums
            gmail_category = os.getenv('GMAIL_CATEGORY', 'primary').lower()
            if gmail_category and gmail_category != 'all':
                query_parts.append(f"category:{gmail_category}")
            
            query = " ".join(query_parts)
            
            # List messages
            results = self.service.users().messages().list(
                userId='me',
                q=query,
                maxResults=max_results
            ).execute()
            
            messages = results.get('messages', [])
            
            if not messages:
                print("No new emails found.")
                return []
            
            emails = []
            latest_id = None
            seen_threads = set()
            
            for msg in messages:
                msg_id = msg['id']
                
                # Skip if we've already processed this email
                if last_id and msg_id == last_id:
                    break
                
                # Only process the LATEST unread message per thread to prevent multiple drafts for the same conversation
                thread_id = msg.get('threadId')
                if thread_id in seen_threads:
                    continue
                seen_threads.add(thread_id)
                
                # Fetch full thread to capture context history, filtering out unsent DRAFTs
                thread = self.service.users().threads().get(
                    userId='me',
                    id=msg['threadId']
                ).execute()
                
                thread_messages = [m for m in thread.get('messages', []) if 'DRAFT' not in m.get('labelIds', [])]
                
                # Find the target original unread message inside the thread for main headers
                target_msg = next((m for m in thread_messages if m['id'] == msg_id), None)
                if not target_msg:
                    target_msg = self.service.users().messages().get(
                        userId='me', id=msg_id, format='full'
                    ).execute()
                
                headers = target_msg['payload']['headers']
                
                email_data = {
                    'sender': self.get_header_value(headers, 'From'),
                    'sender_email': self.extract_email_address(
                        self.get_header_value(headers, 'From')
                    ),
                    'subject': self.get_header_value(headers, 'Subject'),
                    'Your Name': 'Rahul',
                    'email_id': msg_id
                }
                
                # Build context limit to maximum of 3 latest messages
                context_messages = thread_messages[-3:]
                
                if len(context_messages) == 1:
                     email_data['body'] = self.parse_email_body(context_messages[0]['payload'])
                     email_data['thread_context'] = "No previous thread context."
                else:
                    latest_msg = context_messages[-1]
                    email_data['body'] = self.parse_email_body(latest_msg.get('payload', {}))
                    
                    body_parts = []
                    for idx, tmsg in enumerate(context_messages[:-1], 1):
                        t_headers = tmsg.get('payload', {}).get('headers', [])
                        t_sender = self.get_header_value(t_headers, 'From')
                        t_body = self.parse_email_body(tmsg.get('payload', {}))
                        role = "YOU (Rahul)" if "rahul" in t_sender.lower() else "SENDER"
                        body_parts.append(f"--- PREVIOUS EMAIL {idx} (Sent by: {role}) ---\n{t_body}")
                    email_data['thread_context'] = "\n\n".join(body_parts)
                
                emails.append(email_data)
                
                # Track the latest email ID
                if not latest_id:
                    latest_id = msg_id
            
            # Update tracking file with the latest processed email
            if latest_id:
                self.update_last_processed_id(latest_id)
            
            return emails
            
        except HttpError as error:
            print(f"An error occurred: {error}")
            return []


def fetch_emails_from_gmail(max_results: Optional[int] = None) -> List[Dict[str, str]]:
    """
    Convenience function to fetch emails from Gmail
    
    Args:
        max_results: Maximum number of emails to fetch. If None, uses MAX_EMAILS_TO_FETCH env var or defaults to 50
    
    Returns:
        List of email dictionaries
    """
    # Get credentials paths from environment or use defaults
    credentials_path = os.getenv('GMAIL_CREDENTIALS_PATH', 'credentials.json')
    token_path = os.getenv('GMAIL_TOKEN_PATH', 'token.json')
    
    # Get max results from parameter, environment, or default to 50
    if max_results is None:
        max_results = int(os.getenv('MAX_EMAILS_TO_FETCH', '6'))
    
    fetcher = GmailFetcher(credentials_path, token_path)
    return fetcher.fetch_new_emails(max_results=max_results)
