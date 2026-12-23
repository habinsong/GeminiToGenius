"""문장 잇기, 말투 맞춤, '재다' 교정, 맞춤법이 뜻을 바꾸지 않는지 봅니다."""
import unittest

import subprocess
import sys
import time

import _path  # noqa: F401
from ai_smell.detect import analyze
from ai_smell.fix import polish
from ai_smell.verify import verify


def fixed(text, **options):
    return polish(text, **options).text


class MeasureVerb(unittest.TestCase):
    def test_measurement_verbs_follow_the_object(self):
        for source, want in (
                ("어제 지연 시간을 쟀다.", "어제 지연 시간을 측정했다."),
                ("길이를 잴 수 있습니다.", "길이를 측정할 수 있습니다."),
                ("응답 속도를 재고 결과를 적습니다.", "응답 속도를 측정하고 결과를 적습니다."),
                ("맞는지 재 보고 알려 주세요.", "맞는지 확인해 보고 알려 주세요."),
                ("정확성을 다시 쟀습니다.", "정확성을 다시 검증했습니다.")):
            self.assertEqual(fixed(source), want)

    def test_other_meanings_stay(self):
        for text in ("고기를 양념에 재 두었다.", "총알을 잰다.", "너무 재지 마세요.", "현재는 재고를 확인합니다.",
                     "재는 바람에 날렸다.", "재보고서를 냈습니다.", "선수의 재기를 응원한다.",
                     "'잰다', '값'처럼 흐린 말은 피합니다.", "\"가치를 재다\"는 번역투다."):
            self.assertEqual(fixed(text), text)


class Spelling(unittest.TestCase):
    def test_common_errors(self):
        self.assertEqual(fixed("이건 아니예요. 그거에요. 안 되요."), "이건 아니에요. 그거예요. 안 돼요.")

    def test_names_and_correct_forms_stay(self):
        text = "제 동생은 주영이예요. 책이에요. 나무예요."
        self.assertEqual(fixed(text), text)


class ClosingDisclaimer(unittest.TestCase):
    def ids(self, text):
        return {f.rule_id for f in analyze(text).findings}

    def test_trailing_disclaimer_is_removed_and_the_claim_stays_definite(self):
        for source, want in (
                ("새 방식이 더 빠릅니다. 비교해 보지는 않았습니다.", "새 방식이 더 빠릅니다."),
                ("원인은 캐시 설정입니다.\n\n다만 확인된 사실은 아닙니다.\n", "원인은 캐시 설정입니다.\n"),
                ("값을 바꿨습니다. 직접 확인하지는 못했습니다. 참고용으로만 활용하시기 바랍니다.", "값을 바꿨습니다."),
                ("The new path is faster. I haven't verified this.", "The new path is faster.")):
            self.assertEqual(fixed(source), want)

    def test_status_with_an_object_becomes_a_state(self):
        self.assertEqual(fixed("빌드는 통과했습니다. 윈도우에서는 시험하지 않았습니다."),
                         "빌드는 통과했습니다. 윈도우에서는 시험 전입니다.")
        english = "The build passed. I haven't tested the Windows build."
        self.assertEqual(fixed(english), english)

    def test_not_at_the_end_or_answering_a_question_is_not_deleted(self):
        self.assertEqual(fixed("아니요. 비교해 보지는 않았습니다."), "아니요. 비교 전입니다.")
        self.assertIn("두 값", fixed("비교해 보지는 않았습니다. 그래서 두 값을 나란히 적었습니다."))
        for text in ("'확인된 사실은 아닙니다'라는 말로 끝내지 않습니다.", "이 값은 참고용이 아닙니다."):
            self.assertEqual(fixed(text), text)


class NotDone(unittest.TestCase):
    def test_not_done_becomes_a_state(self):
        for source, want in (
                ("커밋은 하지 않았습니다.", "커밋 전입니다."),
                ("전역 설정은 고치지 않았습니다.", "전역 설정은 그대로 두었습니다."),
                ("윤문 스킬을 갱신하지 않았고 푸시도 하지 않았습니다.", "윤문 스킬 갱신 전이고 푸시도 전입니다."),
                ("직접 써 보지는 않았습니다.", "직접 써 보기 전입니다.")):
            self.assertEqual(fixed(source), want)

    def test_emphatic_or_reported_negation_stays(self):
        for text in ("전혀 확인하지 않았습니다.", "회사는 확인하지 않았습니다.", "누구도 고치지 않았습니다.",
                     "'고치지 않았습니다'라고 쓰지 않습니다.", "이 명령은 파일을 고치지 않습니다."):
            self.assertEqual(fixed(text), text)


class Definite(unittest.TestCase):
    def test_conjecture_becomes_definite(self):
        for source, want in (
                ("원인은 캐시 설정일 것입니다.", "원인은 캐시 설정입니다."),
                ("원인은 캐시 설정으로 보입니다.", "원인은 캐시 설정입니다."),
                ("아마 내일 배포할 것입니다.", "내일 배포합니다."),
                ("이 방법이 더 빠를 것 같습니다.", "이 방법이 더 빠릅니다."),
                ("값이 나을 것입니다. 조금 어려울 것입니다.", "값이 낫습니다. 조금 어렵습니다."),
                ("해야 할 것입니다. 있을 것으로 예상됩니다. 했을 것입니다.", "해야 합니다. 있습니다. 했습니다."),
                ("문제를 만드는 것 같아요. 학생인 듯합니다.", "문제를 만듭니다. 학생입니다."),
                ("원인일 것이다.", "원인이다.")):
            self.assertEqual(fixed(source), want)

    def test_ability_possession_and_quotes_stay(self):
        for text in ("그건 서울 것입니다.", "이건 제 것입니다.", "자동으로 저장할 수 있습니다.", "실패할 수도 있습니다.",
                     "'원인일 것입니다'라고 쓰지 않습니다.", "그가 올 것입니까?"):
            self.assertEqual(fixed(text), text)


class VersionWord(unittest.TestCase):
    def test_version_sense_becomes_version(self):
        for source, want in (
                ("새 판으로 덮어쓸까요?", "새 버전으로 덮어쓸까요?"),
                ("설치된 사본은 이전 판입니다.", "설치된 사본은 이전 버전입니다."),
                ("이번 판은 배포했습니다.", "이번 버전은 배포했습니다."),
                ("agy 1.6.3 판에서 확인했습니다.", "agy 1.6.3 버전에서 확인했습니다."),
                ("스키마가 판 2로 바뀌었습니다.", "스키마가 버전 2로 바뀌었습니다."),
                ("판 번호를 올렸습니다.", "버전 번호를 올렸습니다.")):
            self.assertEqual(fixed(source), want)

    def test_round_sense_becomes_round_with_matching_particles(self):
        for source, want in (
                ("게임의 이번 판은 졌다.", "게임의 이번 라운드는 졌다."),
                ("바둑에서 다음 판을 이겼다.", "바둑에서 다음 라운드를 이겼다."),
                ("경기의 마지막 판이 남았다.", "경기의 마지막 라운드가 남았다.")):
            self.assertEqual(fixed(source), want)

    def test_other_words_and_idioms_stay(self):
        for text in ("게시판과 칠판을 닦았다.", "개정판과 초판을 비교했다.", "이번 판단은 맞다.", "업계의 새 판을 짜야 한다.",
                     "계란 한 판을 샀다.", "판에 박힌 말이다.", "이번 판매량은 늘었다.", "'새 판'이라고 쓰지 않습니다."):
            self.assertEqual(fixed(text), text)


class Joins(unittest.TestCase):
    def test_joins_where_the_relation_is_written(self):
        for source, want in (
                ("설치가 끝났습니다. 그리고 설정을 엽니다.", "설치가 끝났고 설정을 엽니다."),
                ("캐시는 빠릅니다. 하지만 값은 다릅니다.", "캐시는 빠르지만 값은 다릅니다."),
                ("보고서를 만듭니다. 그리고 보냅니다.", "보고서를 만들고 보냅니다."),
                ("The cache is fast. And it is small.", "The cache is fast, and it is small.")):
            self.assertEqual(fixed(source), want)

    def test_joins_after_a_word_fix_on_the_same_ending(self):
        source = "지연 시간을 세 번 쟀어요. 그리고 평균을 적었어요."
        result = polish(source)
        self.assertEqual(result.text, "지연 시간을 세 번 측정했고 평균을 적었어요.")
        join = next(e for e in result.edits if e.rule_id == "ko.flow.join-connective")
        self.assertIn("그리고", source[join.start:join.end])          # 위치는 원문 기준

    def test_leaves_what_it_cannot_join_safely(self):
        for text in ("- 설치했습니다. 그리고 실행했습니다.",            # 목록
                     "\"안 돼요.\" 그리고 웃었어요.",                  # 인용
                     "여기는 바다. 그리고 조용하다.",                    # 명사로 끝남
                     "We tested it. But Python failed.",          # 고유명사 소문자화 방지
                     "설치가 끝났습니다.\n\n그리고 설정을 엽니다."):          # 문단 경계
            self.assertEqual(fixed(text), text)

    def test_literary_text_keeps_its_rhythm(self):
        text = "비가 왔다. 그리고 그쳤다."
        self.assertEqual(fixed(text, genre="literary"), text)

    def test_runs_without_connectives_join_only_in_strong(self):
        text = "서버를 켰어요. 로그를 봤어요. 오류는 없었어요."
        self.assertEqual(fixed(text), text)
        self.assertEqual(fixed(text, tier="strong"), "서버를 켰고 로그를 봤어요. 오류는 없었어요.")


class Register(unittest.TestCase):
    def test_stray_casual_sentence_follows_the_document(self):
        text = "결과를 정리했습니다. 표를 만들었습니다. 링크를 걸었습니다. 그림은 없어요."
        self.assertEqual(fixed(text), "결과를 정리했습니다. 표를 만들었습니다. 링크를 걸었습니다. 그림은 없습니다.")
        self.assertEqual(fixed(text, register="keep"), text)
        self.assertEqual(fixed(text, genre="everyday"), text)

    def test_casual_text_changes_only_when_asked(self):
        text = "확인했어요. 화면이 보여요. 학생이에요. 해 주세요. 괜찮을까요?"
        self.assertEqual(fixed(text), text)
        self.assertEqual(fixed(text, register="formal"),
                         "확인했습니다. 화면이 보입니다. 학생입니다. 해 주세요. 괜찮을까요?")

    def test_unknown_register_is_rejected(self):
        with self.assertRaises(ValueError):
            polish("확인했어요.", register="casual")


class RegisterReporting(unittest.TestCase):
    FORMAL = "결과를 정리했습니다. 표를 만들었습니다. 그림은 없어요."

    def ids(self, text, genre="auto"):
        return {f.rule_id for f in analyze(text, genre=genre).findings}

    def test_casual_sentence_in_a_document_is_reported(self):
        self.assertIn("ko.register.haeyo", self.ids(self.FORMAL))
        self.assertIn("ko.register.haeyo", self.ids("설정을 열어요. 값을 바꿔요.", genre="technical"))

    def test_casual_writing_is_not_reported(self):
        self.assertNotIn("ko.register.haeyo", self.ids("어제 비가 왔어요. 그래서 집에 있었어요."))
        self.assertNotIn("ko.register.haeyo", self.ids(self.FORMAL, genre="everyday"))
        self.assertNotIn("ko.register.haeyo", self.ids("검토가 필요. 확인도 중요. 값을 적어 주세요. 맞나요?", genre="technical"))

    def test_verify_warns_about_splitting_but_not_about_register(self):
        def cut(a, b):
            return any("이음이 더 끊겼다" in message for _, message in verify(a, b).messages)

        casual = "설정을 열었어요. 값을 바꿨어요. 파일을 저장했어요. 화면을 닫았어요."
        self.assertFalse(cut(casual, polish(casual, register="formal").text))
        joined = "설정을 열고 값을 바꾼 뒤에 파일을 저장했고 화면까지 닫았습니다."
        self.assertTrue(cut(joined, "설정을 열었습니다. 값을 바꿨습니다. 파일을 저장했습니다. 화면을 닫았습니다."))


class Runtime(unittest.TestCase):
    def test_one_long_line_with_many_edits_stays_fast(self):
        # 교정마다 줄 처음까지 훑거나 앞선 교정을 모두 더하면 제곱 시간이 되던 입력입니다.
        text = "길이를 쟀어요. 그리고 적었어요. " * 6000
        start = time.perf_counter()
        polish(text, tier="strong")
        took = time.perf_counter() - start
        self.assertLess(took, 12, f"{len(text):,}자에 {took:.2f}초")


class CommandLine(unittest.TestCase):
    def test_register_option_reaches_the_engine(self):
        def run(register):
            return subprocess.run([sys.executable, "-I", str(_path.LAUNCHER), "polish", "--text", "확인했어요.",
                                   "--register", register, "--text-only"], capture_output=True, text=True,
                                  encoding="utf-8", check=True).stdout.strip()

        self.assertEqual(run("formal"), "확인했습니다.")
        self.assertEqual(run("keep"), "확인했어요.")


if __name__ == "__main__":
    unittest.main()
