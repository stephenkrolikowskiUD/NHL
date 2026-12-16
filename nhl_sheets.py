"""Quota-aware Google Sheets reads shared by the NHL grading job."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
import random
import time

import gspread
from google.oauth2.service_account import Credentials


def _retry_after(header):
    if not header:
        return 0
    if header.isdigit():
        return int(header)
    try:
        return (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return 0


class SheetsHTTPClient(gspread.HTTPClient):
    def request(self, method, endpoint, *args, **kwargs):
        # Separate steps share one per-minute quota. Retry the rejected read,
        # never an append or an entire grading step.
        for attempt in range(3):
            try:
                return super().request(method, endpoint, *args, **kwargs)
            except gspread.exceptions.APIError as exc:
                if method.upper() != 'GET' or exc.response.status_code != 429 or attempt == 2:
                    raise
                delay = max(65 + 25 * attempt, _retry_after(exc.response.headers.get('Retry-After')))
                if delay > 120:
                    raise
                delay += random.uniform(0, 3)
                print(f'Google Sheets read quota reached; retry {attempt+1}/2 in {delay:.1f}s', flush=True)
                time.sleep(delay)


class GradingBook:
    """One tab directory per workflow step. Never cache cell values or grades."""
    def __init__(self, book):
        self._book = book
        self._tabs = {sheet.title: sheet for sheet in book.worksheets()}

    def worksheet(self, title):
        if title not in self._tabs:
            raise gspread.exceptions.WorksheetNotFound(title)
        return self._tabs[title]

    def add_worksheet(self, title, **kwargs):
        sheet = self._book.add_worksheet(title=title, **kwargs)
        self._tabs[title] = sheet
        return sheet


def open_report_book():
    credentials = Credentials.from_service_account_info(
        json.loads(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON']),
        scopes=['https://www.googleapis.com/auth/spreadsheets'])
    client = gspread.authorize(credentials, http_client=SheetsHTTPClient)
    return GradingBook(client.open_by_key('1OpER7aRmMFWyxMONdg_LqiyQ47cA3dWRSR8UEQH8FIM'))
