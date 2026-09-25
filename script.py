import json
import os
import sys
import time
import requests
from dotenv import load_dotenv

# Load environment variables from the .env file
load_dotenv()

# --- CONFIGURATION ---
ORGANISATION_ID = os.getenv("KEEPING_ORG_ID")
API_TOKEN = os.getenv("KEEPING_API_TOKEN")
INPUT_FILE_NAME = "input.json" 

if not ORGANISATION_ID or not API_TOKEN:
    print("❌ Error: Missing KEEPING_ORG_ID or KEEPING_API_TOKEN in the .env file.")
    sys.exit(1)

ENDPOINT_URL = f"https://api.keeping.nl/v1/{ORGANISATION_ID}/time-entries"

HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Authorization": f"Bearer {API_TOKEN}",
    "User-Agent": "JiraToKeepingUploader (your.email@example.com)",
}

def load_entries_from_file(filename):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(script_dir, filename)

    if not os.path.exists(file_path):
        print(f"❌ Error: Could not find '{filename}' in {script_dir}")
        sys.exit(1)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, list):
                print("❌ Error: JSON file root must be an array/list of entry objects.")
                sys.exit(1)
            return data
    except json.JSONDecodeError as e:
        print(f"❌ Error decoding JSON in '{filename}': {e}")
        sys.exit(1)

def upload_time_entries(entries):
    print(f"Starting batch upload of {len(entries)} entries from file...\n")

    for idx, entry in enumerate(entries, start=1):
        date = entry.get("date", "Unknown Date")
        hours = entry.get("hours", 0)
        print(f"[{idx}/{len(entries)}] Uploading {hours}h for {date}...")

        try:
            response = requests.post(ENDPOINT_URL, headers=HEADERS, json=entry)

            if response.status_code == 201:
                response_data = response.json()
                entry_id = response_data.get("time_entry", {}).get("id", "N/A")
                print(f"  ✓ Success! Created time_entry ID: {entry_id}")
            else:
                print(f"  ✗ Failed ({response.status_code}): {response.text}")

        except requests.exceptions.RequestException as e:
            print(f"  ✗ Network error occurred: {e}")

        # Sleep to respect Keeping's rate limits
        time.sleep(0.5)

    print("\nBatch process finished.")

if __name__ == "__main__":
    entries = load_entries_from_file(INPUT_FILE_NAME)
    upload_time_entries(entries)