from dataclasses import dataclass, field


@dataclass
class Author:
    nickname: str = ""
    signature: str = ""
    unique_id: str = ""
    followers: int | None = None

    @property
    def key(self) -> str:
        return self.nickname + "\x1f" + self.signature


@dataclass
class Video:
    id: str
    title: str = ""
    publish_ts: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    collects: int | None = None
    author: Author = field(default_factory=Author)
    link: str = ""
    text: str = ""
    text_status: str = "empty"


@dataclass
class Candidate:
    video: Video
    source: str
    score: float = 0
    score_detail: dict = field(default_factory=dict)


@dataclass
class Card:
    relevance: int
    headline: str
    why_viral: list[str]
    hook_type: str
    angle: str
    beats: list[str]
    pain_point: str
    takeaways: list[str]
    risk: list[str]
    basis: str
