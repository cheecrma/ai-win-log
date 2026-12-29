"""네트워크 없이 도는 규칙 확인. 실행: python -m unittest discover tests"""
import unittest
from datetime import datetime

from pipeline import __main__ as pipe
from pipeline import curate
from pipeline.common import KST, load_config
from pipeline.instagram import build_caption, build_comment, build_reel_caption, hashtags
from pipeline.sources import BAD_RE, allowed, official_name, source_label

DT = datetime(2026, 12, 27, 8, tzinfo=KST)
TEXT = ("Until now each motion had to be scripted by hand for the robot. With this release the agent turns a spoken "
        "request into actions. It finishes tasks 3.5 times faster than the previous controller in our tests. ") * 5


def src(**k):
    return {"id": "a", "source": "NVIDIA", "type": "blog", "title": "t", "published": "2026-12-26", "summary": "s",
            "url": "https://huggingface.co/blog/nvidia/x", "image": "", "youtube_id": "", "page_url": "",
            "video_file_url": "", "videos": ["https://x/v.mp4"], **k}


GOOD = {"usable": True, "diff_quote": "Until now each motion had to be scripted by hand for the robot.",
        "cover_hook": "로봇이 말귀를 알아들어요", "headline": "말로 움직여요", "body": "로봇을 보세요", "before": "손으로 짰어요",
        "after": "말로 돼요", "steps": ["하나", "둘", "셋"], "notable": "다시 시도해요", "access": "", "question": "어때요?",
        "company_tag": "#NVIDIA",
        "number": {"value": "3.5배", "label": "빨라진 속도",
                   "quote": "It finishes tasks 3.5 times faster than the previous controller in our tests."}}


class Rules(unittest.TestCase):
    def write(self, **change):
        curate._ask = lambda *_: {**GOOD, **change}
        return curate.write_topic({"ids": ["a"], "srcs": [src()], "category": "로봇", "product": "Microduck", "brief": "b"}, TEXT)

    def test_personal_models_blocked(self):
        for u in ("OliviaRossi/Minimax-H3", "spaces/AST-1320/Wan", "blog/someone/post", "AmaLS367/MiniMax-H3-AmaFloat"):
            self.assertFalse(allowed({"title": "", "url": "https://huggingface.co/" + u}), u)
        for u, n in (("MiniMaxAI/MiniMax-H3", "MiniMax"), ("spaces/facebook/x", "Meta AI"), ("blog/nvidia/x", "NVIDIA"),
                     ("blog/some-official-post", "Hugging Face")):
            self.assertEqual(official_name("https://huggingface.co/" + u), n)

    def test_bad_words(self):
        self.assertTrue(BAD_RE.search("Sulphur3-10Erosmax-SingularityV2"))
        self.assertFalse(BAD_RE.search("Zeros and heroes"))

    def test_label_never_claims_official_for_personal(self):
        self.assertNotIn("공식", source_label({"source": "x", "url": "https://huggingface.co/OliviaRossi/m"}))
        self.assertEqual(source_label({"source": "OpenAI", "url": "https://openai.com/index/x"}), "OpenAI 공식 발표")

    def test_write_ok(self):
        c = self.write()
        self.assertEqual(c["number"]["value"], "3.5배")

    def test_no_difference_rejected(self):
        self.assertIsNone(self.write(usable=False))
        self.assertIsNone(self.write(diff_quote="The old system could never do any of these things at all."))

    def test_made_up_number_dropped(self):
        self.assertIsNone(self.write(number={**GOOD["number"], "value": "10배"})["number"])

    def test_category_cooldown(self):
        posts = [{"date": "2026-12-26", "cover_hook": "글 한 줄이 영상이 돼요", "cards": [{}]},
                 {"date": "2026-12-22", "cover_hook": "말 한마디로 로봇이 움직여요", "cards": [{}]},
                 {"date": "2026-12-20", "category": "코딩", "cards": [{}]}]
        used = curate.recent_categories(posts, DT, 6)
        self.assertEqual(used, {"영상 생성": 1, "로봇": 5})
        T = lambda c: {"category": c}
        self.assertEqual(curate.order_topics([T("영상 생성"), T("코딩")], used), [T("코딩")])
        self.assertEqual(curate.order_topics([T("영상 생성"), T("로봇")], used), [T("로봇")])

    def test_spare_only_after_fresh_rejected(self):
        T = lambda p, c, **k: {"product": p, "category": c, "ids": [p], "srcs": [src(id=p)], **k}
        old = (pipe.article_text, pipe.write_topic, pipe.prepare_videos, pipe.scroll_fill)
        try:
            pipe.article_text = lambda url: "x" * 700
            pipe.scroll_fill = lambda card, tag: "scroll"
            topics = lambda: [T("새", "검색, 앱"), T("예비", "로봇", spare=True)]
            # 새 유형에 영상이 없어도 글이 좋으면 예비로 넘어가지 않는다
            pipe.write_topic = lambda t, text: {"product": t["product"]}
            pipe.prepare_videos = lambda card, tag: ["v"] if card["product"] == "예비" else []
            self.assertEqual(pipe.choose({}, topics(), "x")[3]["product"], "새")
            # 새 유형이 탈락하면 예비를 쓴다
            pipe.write_topic = lambda t, text: {"product": t["product"]} if t["product"] == "예비" else None
            self.assertEqual(pipe.choose({}, topics(), "x")[3]["product"], "예비")
            # 예비에 시연 영상이 없으면 원문 화면으로 대신하지 않고 올리지 않는다
            pipe.prepare_videos = lambda card, tag: []
            self.assertIsNone(pipe.choose({}, topics(), "x"))
            # 예비도 기준에 못 미치면 올리지 않는다
            pipe.write_topic = lambda t, text: None
            self.assertIsNone(pipe.choose({}, topics(), "x"))
        finally:
            pipe.article_text, pipe.write_topic, pipe.prepare_videos, pipe.scroll_fill = old

    def test_spare_order(self):
        posts = [{"date": "2026-12-26", "category": "대화, 모델", "cards": [{"product": "p"}]},
                 {"date": "2026-12-25", "category": "에이전트", "cards": [{"product": "q"}]}]
        cands = [src(id=i) for i in "abc"]
        ask, curate._ask = curate._ask, lambda *_: {"topics": [
            {"candidate_ids": ["a"], "product": "모델", "category": "대화, 모델"},
            {"candidate_ids": ["b"], "product": "에이전트", "category": "에이전트"},
            {"candidate_ids": ["c"], "product": "앱", "category": "검색, 앱"}]}
        try:
            out = curate.rank_topics({}, cands, posts, DT)
        finally:
            curate._ask = ask
        self.assertEqual([(t["product"], bool(t.get("spare"))) for t in out],
                         [("앱", False), ("에이전트", True), ("모델", True)])

    def test_captions(self):
        cfg, card = load_config(), self.write()
        post = {"date": "2026-12-27", "cards": [card], "briefs": [
            {"product": "Suno", "brief": "음정을 고쳐요", "source": "Suno", "url": "https://suno.com/blog/x"}]}
        cap, reel = build_caption(post, cfg), build_reel_caption(post, cfg, card)
        for t in (cap, reel):
            self.assertLessEqual(t.count("#"), 5)
            self.assertNotIn("—", t)
        self.assertNotEqual(cap.split("\n")[0], reel.split("\n")[0])
        self.assertIn("suno.com/blog/x", build_comment(post))
        self.assertEqual(hashtags(card, cfg), "#NVIDIA #로봇 #AI뉴스 #생성형AI #인공지능")
        print("\n" + cap + "\n-----\n" + reel + "\n-----\n" + build_comment(post))


if __name__ == "__main__":
    unittest.main()
