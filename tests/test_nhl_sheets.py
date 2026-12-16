import unittest
from unittest.mock import Mock, call, patch

import gspread

import nhl_sog_role_study as study
from nhl_sheets import GradingBook, SheetsHTTPClient


def response(code, values=None, headers=None):
    result = Mock(status_code=code, ok=code == 200, headers=headers or {})
    result.json.return_value = (
        {"range": "A1:A2", "majorDimension": "ROWS", "values": values} if code == 200 else
        {"error": {"code": code, "message": "Request failed", "status": "RESOURCE_EXHAUSTED"}}
    )
    return result


class GraderSheetsTests(unittest.TestCase):
    def setUp(self):
        self.sleep = self.enterContext(patch("nhl_sheets.time.sleep"))
        self.enterContext(patch("nhl_sheets.random.uniform", return_value=0))
        self.client = SheetsHTTPClient(None, session=Mock())
        self.request = self.client.session.request
        self.book = Mock()
        self.book.worksheets.return_value = [
            gspread.Worksheet(self.book, {"title": study.HISTORY, "sheetId": 1},
                              "book", self.client)
        ]
        self.grading = GradingBook(self.book)

    def test_retries_throttled_read_but_never_caches_values(self):
        self.request.side_effect = [
            response(429, headers={"Retry-After": "75"}),
            response(200, [["KEY"], ["first"]]),
            response(200, [["KEY"], ["fresh"]]),
        ]
        self.assertEqual(study.read_rows(self.grading, study.HISTORY), [{"KEY": "first"}])
        self.assertEqual(study.read_rows(self.grading, study.HISTORY), [{"KEY": "fresh"}])
        self.sleep.assert_called_once_with(75)
        self.book.worksheets.assert_called_once_with()
        self.assertEqual(self.request.call_count, 3)

    def test_new_tab_is_available_without_refreshing_directory(self):
        self.assertEqual(study.read_rows(self.grading, study.DETAIL), [])
        sheet = self.grading.add_worksheet(title=study.DETAIL, rows=100, cols=3)
        self.assertIs(self.grading.worksheet(study.DETAIL), sheet)
        self.book.worksheets.assert_called_once_with()

    def test_does_not_replay_writes_or_other_errors(self):
        for method, code in [("post", 429), ("put", 429), ("get", 403)]:
            with self.subTest(method=method):
                self.request.reset_mock()
                self.request.return_value = response(code)
                with self.assertRaises(gspread.exceptions.APIError):
                    self.client.request(method, "https://example.invalid")
                self.request.assert_called_once()
                self.sleep.assert_not_called()

    def assert_study_stops_without_replacing_results(self, error):
        with patch("nhl_sheets.open_report_book", return_value=self.grading), \
                patch.object(study, "write_rows") as write, patch.object(study, "report") as report:
            with self.assertRaises(error):
                study.main()
            report.assert_not_called()
            self.assertEqual([c.args[1] for c in write.call_args_list], [study.STATUS, study.STATUS])
            self.assertEqual(write.call_args.args[2][0]["STATUS"], "FAILED")

    def test_persistent_throttling_is_not_treated_as_empty_history(self):
        self.request.return_value = response(429)
        self.assert_study_stops_without_replacing_results(gspread.exceptions.APIError)
        self.assertEqual(self.sleep.call_args_list, [call(65), call(90)])
        self.assertEqual(self.request.call_count, 3)

    def test_missing_captures_do_not_erase_existing_results(self):
        with patch.object(study, "read_rows", side_effect=[[], [{"KEY": "saved"}]]):
            self.assert_study_stops_without_replacing_results(RuntimeError)
