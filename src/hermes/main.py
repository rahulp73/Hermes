#!/usr/bin/env python
import sys
import warnings
import os
from datetime import datetime

from hermes.crew import Hermes

warnings.filterwarnings("ignore", category=SyntaxWarning, module="pysbd")

# This main file is intended to be a way for you to run your
# crew locally, so refrain from adding unnecessary logic into this file.
# Replace with inputs you want to test with, it will automatically
# interpolate any tasks and agents information

# Disable CrewAI telemetry only
os.environ['CREWAI_DISABLE_TELEMETRY'] = 'true'

def run():
    """
    Run the crew for multiple emails fetched from Gmail.
    """
    from hermes.email_fetcher import fetch_emails_from_gmail
    
    print("\n" + "="*80)
    print("Fetching emails from Gmail...")
    print("="*80 + "\n")
    
    try:
        # Fetch emails from Gmail
        emails = fetch_emails_from_gmail()
        
        if not emails:
            print("\n" + "="*80)
            print("No new emails to process.")
            print("="*80 + "\n")
            return
        
        print(f"Found {len(emails)} new email(s) to process.\n")
        
    except FileNotFoundError as e:
        print(f"\n✗ Error: {e}")
        print("\nPlease set up Gmail OAuth credentials:")
        print("1. Go to Google Cloud Console")
        print("2. Create a project and enable Gmail API")
        print("3. Create OAuth 2.0 credentials (Desktop app)")
        print("4. Download credentials.json to project root")
        return
    except Exception as e:
        print(f"\n✗ Error fetching emails: {e}")
        return

    # Process each email in the list
    idx = 1
    for email_inputs in emails:
        print(f"\n{'='*80}")
        print(f"Processing Email {idx}/{len(emails)}")
        print(f"From: {email_inputs['sender']}")
        print(f"Subject: {email_inputs['subject']}")
        print(f"{'='*80}\n")
        
        try:
            result = Hermes().crew().kickoff(inputs=email_inputs)
            print(f"\n✓ Successfully processed email {idx} from {email_inputs['sender']}")
        except Exception as e:
            print(f"\n✗ Error processing email {idx} from {email_inputs['sender']}: {e}")
            # Continue processing remaining emails even if one fails
        
        idx += 1
    
    print(f"\n{'='*80}")
    print(f"Completed processing {len(emails)} email(s)")
    print(f"{'='*80}\n")


def train():
    """
    Train the crew for a given number of iterations.
    """
    inputs = {
        "topic": "AI LLMs",
        'current_year': str(datetime.now().year)
    }
    try:
        Hermes().crew().train(n_iterations=int(sys.argv[1]), filename=sys.argv[2], inputs=inputs)

    except Exception as e:
        raise Exception(f"An error occurred while training the crew: {e}")

def replay():
    """
    Replay the crew execution from a specific task.
    """
    try:
        Hermes().crew().replay(task_id=sys.argv[1])

    except Exception as e:
        raise Exception(f"An error occurred while replaying the crew: {e}")

def test():
    """
    Test the crew execution and returns the results.
    """
    inputs = {
        "topic": "AI LLMs",
        "current_year": str(datetime.now().year)
    }

    try:
        Hermes().crew().test(n_iterations=int(sys.argv[1]), eval_llm=sys.argv[2], inputs=inputs)

    except Exception as e:
        raise Exception(f"An error occurred while testing the crew: {e}")

def run_with_trigger():
    """
    Run the crew with trigger payload.
    """
    import json

    if len(sys.argv) < 2:
        raise Exception("No trigger payload provided. Please provide JSON payload as argument.")

    try:
        trigger_payload = json.loads(sys.argv[1])
    except json.JSONDecodeError:
        raise Exception("Invalid JSON payload provided as argument")

    inputs = {
        "crewai_trigger_payload": trigger_payload,
        "topic": "",
        "current_year": ""
    }

    try:
        result = Hermes().crew().kickoff(inputs=inputs)
        return result
    except Exception as e:
        raise Exception(f"An error occurred while running the crew with trigger: {e}")
