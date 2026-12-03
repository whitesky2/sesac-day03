import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from resume.solar import (
    SolarAPIError,
    build_payload,
    load_api_key,
    parse_completion_response,
)


class LoadAPIKeyTests(unittest.TestCase):
    def test_reads_quoted_key_from_env_file_without_changing_it(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("UPSTAGE_API_KEY='test-key-with-#-inside'\n", encoding="utf-8")

            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(load_api_key(env_file), "test-key-with-#-inside")

    def test_environment_key_takes_precedence(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("UPSTAGE_API_KEY=file-key\n", encoding="utf-8")

            with patch.dict(os.environ, {"UPSTAGE_API_KEY": "process-key"}, clear=True):
                self.assertEqual(load_api_key(env_file), "process-key")


class BuildPayloadTests(unittest.TestCase):
    def test_builds_solar_mini4_structured_request_from_all_four_inputs(self):
        payload = build_payload(
            cover_letter="자기소개서 내용",
            job_posting="채용 공고 내용",
            company_info="회사 소개 내용",
            experience="경력 경험 내용",
            max_characters=500,
        )

        self.assertEqual(payload["model"], "solar-mini-4-260922")
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertTrue(payload["response_format"]["json_schema"]["strict"])
        user_message = payload["messages"][1]["content"]
        for value in ("자기소개서 내용", "채용 공고 내용", "회사 소개 내용", "경력 경험 내용"):
            self.assertIn(value, user_message)
        self.assertIn("500", user_message)


class ParseCompletionTests(unittest.TestCase):
    def test_parses_valid_structured_review(self):
        expected = {
            "revised_letter": "수정된 자기소개서",
            "change_summary": "행동과 결과를 앞에 두었습니다.",
            "job_matches": [
                {
                    "requirement": "사용자 문제 정리",
                    "evidence": "설문 50건을 읽고 불편 세 가지를 묶음",
                    "connection": "사용자 요구를 정리한 경험입니다.",
                }
            ],
        }
        response = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": json.dumps(expected, ensure_ascii=False)},
                }
            ]
        }

        self.assertEqual(parse_completion_response(response), expected)

    def test_rejects_truncated_completion(self):
        response = {
            "choices": [
                {"finish_reason": "length", "message": {"content": "{}"}}
            ]
        }

        with self.assertRaisesRegex(SolarAPIError, "끝까지 생성되지 않았습니다"):
            parse_completion_response(response)

    def test_rejects_missing_result_fields(self):
        response = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": '{"revised_letter":"수정안"}'},
                }
            ]
        }

        with self.assertRaisesRegex(SolarAPIError, "필수 결과 항목"):
            parse_completion_response(response)


if __name__ == "__main__":
    unittest.main()
