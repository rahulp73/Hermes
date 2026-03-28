#!/usr/bin/env python
import argparse
import sys
import warnings
import os
from datetime import datetime

from hermes.crew import Hermes
from hermes.draft_history import get_draft_history_store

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
    draft_history_store = get_draft_history_store()

    try:
        draft_history_store.initialize()
    except Exception as e:
        print(f"Warning: draft history vector database could not be initialized: {e}")
    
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
        try:
            email_inputs["prior_draft_context"] = draft_history_store.build_context(
                sender=email_inputs["sender"],
                subject=email_inputs["subject"],
                body=email_inputs["body"],
            )
        except Exception as e:
            email_inputs["prior_draft_context"] = (
                "Draft history lookup was unavailable for this run."
            )
            print(
                f"Warning: failed to load draft history for {email_inputs['sender']}: {e}"
            )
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


def inspect_draft_history():
    """
    Inspect stored draft-history entries in the local vector database.
    """
    parser = argparse.ArgumentParser(
        prog="inspect_draft_history",
        description="Inspect draft-history entries stored in the local vector database.",
    )
    parser.add_argument(
        "--sender",
        help="Optional sender filter. Accepts an email address, full From header, or name substring.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of entries to display.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Print the full stored draft body instead of a preview.",
    )
    args = parser.parse_args(sys.argv[1:])

    store = get_draft_history_store()
    store.initialize()
    entries = store.list_drafts(sender=args.sender, limit=max(args.limit, 1))

    if not entries:
        filter_text = f" for '{args.sender}'" if args.sender else ""
        print(f"No draft-history entries found{filter_text}.")
        return

    print("\n" + "=" * 80)
    print(f"Draft history entries: {len(entries)}")
    if args.sender:
        print(f"Filter: {args.sender}")
    print("=" * 80 + "\n")

    for index, entry in enumerate(entries, start=1):
        metadata = entry["metadata"]
        document = entry["document"].strip()
        preview = document if args.full else document[:600].strip()
        if not args.full and len(document) > 600:
            preview += "\n..."

        print(f"[{index}] Created: {metadata.get('created_at', 'Unknown')}")
        print(f"Sender: {metadata.get('sender', 'Unknown')}")
        print(f"Sender Email: {metadata.get('sender_email', 'Unknown')}")
        print(f"Subject: {metadata.get('subject', 'Unknown')}")
        print(f"Draft ID: {metadata.get('draft_id', 'Unknown')}")
        print(f"Original Email ID: {metadata.get('original_email_id', 'Unknown')}")
        print("Stored Document:")
        print(preview or "(empty)")
        print("\n" + "-" * 80 + "\n")
