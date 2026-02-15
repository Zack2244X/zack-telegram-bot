"""Visualization engine for word clouds and sentiment charts."""

import io
import logging

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from wordcloud import WordCloud
import arabic_reshaper
from bidi.algorithm import get_display

from config.settings import WC_WIDTH, WC_HEIGHT, FONT_PATH
from engines.nlp_engine import nlp_engine

logger = logging.getLogger(__name__)


class Visualizer:
    TONE_MAP = {
        "Educational": "🎓 تعليمي",
        "Casual": "😎 دردشة",
        "Serious": "🧠 جاد",
        "Angry": "🔥 غاضب",
        "Motivational": "💪 تحفيزي"
    }

    @staticmethod
    def generate_wordcloud(text, lang):
        try:
            weighted = nlp_engine.extract_weighted_keywords(text, lang)
            if not weighted:
                return None
            final = weighted
            if lang != "ENG":
                final = {}
                for w, v in weighted.items():
                    try:
                        final[get_display(arabic_reshaper.reshape(w))] = v
                    except:
                        final[w] = v
            wc = WordCloud(
                width=WC_WIDTH, height=WC_HEIGHT,
                background_color='white', font_path=FONT_PATH,
                colormap='viridis', mode="RGB"
            ).generate_from_frequencies(final)
            buf = io.BytesIO()
            wc.to_image().save(buf, format='PNG')
            buf.seek(0)
            return buf
        except:
            return None

    @staticmethod
    def generate_sentiment_chart(score, tone):
        try:
            score = max(0, min(float(score), 10))
            plt.figure(figsize=(7, 2.5))
            plt.barh(['Sentiment'], [score],
                     color='#ff4d4d' if score < 4 else '#00cc66', height=0.4)
            plt.xlim(0, 10)
            plt.title(f"Tone: {Visualizer.TONE_MAP.get(tone, 'عام')}")
            buf = io.BytesIO()
            plt.savefig(buf, format='png', dpi=100)
            buf.seek(0)
            plt.close('all')
            return buf
        except:
            return None
