"""Feedback subsystem: LLM-as-judge scoring and signal aggregation."""

from shield.learning.optimize.feedback.collector import FeedbackCollector
from shield.learning.optimize.feedback.judge import TraceJudge

__all__ = ["TraceJudge", "FeedbackCollector"]
