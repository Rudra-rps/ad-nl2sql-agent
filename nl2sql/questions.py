"""Fixed evaluation set: 30 questions, each with a hand-written gold SQL query.

The correct answer is whatever the gold SQL returns on the seeded database, so
answers never drift from the data. Dates follow data.REFERENCE_DATE (2026-12-28):
last week = 2026-12-21..2026-12-27.
"""
from __future__ import annotations

J = ("daily_stats s JOIN creatives c ON c.creative_id = s.creative_id "
     "JOIN products p ON p.product_id = c.product_id JOIN brands b ON b.brand_id = p.brand_id")
LW = "s.stat_date BETWEEN '2026-12-21' AND '2026-12-27'"
PW = "s.stat_date BETWEEN '2026-12-14' AND '2026-12-20'"
DEC = "s.stat_date BETWEEN '2026-12-01' AND '2026-12-31'"
NOV = "s.stat_date BETWEEN '2026-11-01' AND '2026-11-30'"
ROAS = "SUM(s.revenue_inr) / SUM(s.spend_inr)"
CTR = "SUM(s.clicks) * 1.0 / SUM(s.impressions)"

QUESTIONS: list[tuple[str, str]] = [
    ("How many brands are in the database?",
     "SELECT COUNT(*) FROM brands"),
    ("What was the total ad spend across all brands in December 2026?",
     f"SELECT SUM(s.spend_inr) FROM daily_stats s WHERE {DEC}"),
    ("Which platform had the highest total spend last week?",
     f"SELECT c.platform FROM {J} WHERE {LW} GROUP BY c.platform ORDER BY SUM(s.spend_inr) DESC LIMIT 1"),
    ("Which creative had the best ROAS for Neemora last week?",
     f"SELECT c.name FROM {J} WHERE b.name='Neemora' AND {LW} GROUP BY c.creative_id ORDER BY {ROAS} DESC LIMIT 1"),
    ("What was Kadak Brew's total revenue last week?",
     f"SELECT SUM(s.revenue_inr) FROM {J} WHERE b.name='Kadak Brew' AND {LW}"),
    ("What was Loomline's overall ROAS in December 2026?",
     f"SELECT {ROAS} FROM {J} WHERE b.name='Loomline' AND {DEC}"),
    ("Which brand had the highest ROAS last week?",
     f"SELECT b.name FROM {J} WHERE {LW} GROUP BY b.brand_id ORDER BY {ROAS} DESC LIMIT 1"),
    ("What was the click-through rate of Pebble Pets ads on meta last week?",
     f"SELECT {CTR} FROM {J} WHERE b.name='Pebble Pets' AND c.platform='meta' AND {LW}"),
    ("How many purchases did Saffra Beauty get from youtube ads in the last 14 days?",
     f"SELECT SUM(s.purchases) FROM {J} WHERE b.name='Saffra Beauty' AND c.platform='youtube' "
     "AND s.stat_date BETWEEN '2026-12-14' AND '2026-12-27'"),
    ("Which Neemora product got the most purchases last week?",
     f"SELECT p.name FROM {J} WHERE b.name='Neemora' AND {LW} GROUP BY p.product_id ORDER BY SUM(s.purchases) DESC LIMIT 1"),
    ("Which brand spent the most on google ads in November 2026?",
     f"SELECT b.name FROM {J} WHERE c.platform='google' AND {NOV} GROUP BY b.brand_id ORDER BY SUM(s.spend_inr) DESC LIMIT 1"),
    ("What was Kadak Brew's cost per purchase (CPA) last week?",
     f"SELECT SUM(s.spend_inr) / SUM(s.purchases) FROM {J} WHERE b.name='Kadak Brew' AND {LW}"),
    ("List the names of Loomline's creatives that run on youtube.",
     "SELECT c.name FROM creatives c JOIN products p ON p.product_id=c.product_id JOIN brands b ON b.brand_id=p.brand_id "
     "WHERE b.name='Loomline' AND c.platform='youtube'"),
    ("Among creatives with at least 100000 total impressions, which one has the lowest click-through rate overall?",
     f"SELECT c.name FROM {J} GROUP BY c.creative_id HAVING SUM(s.impressions) >= 100000 ORDER BY {CTR} ASC LIMIT 1"),
    ("How many creatives were launched in December 2026?",
     "SELECT COUNT(*) FROM creatives WHERE launch_date BETWEEN '2026-12-01' AND '2026-12-31'"),
    ("What was the total spend on video-format creatives last week?",
     f"SELECT SUM(s.spend_inr) FROM {J} WHERE c.format='video' AND {LW}"),
    ("Which day last week had the highest total revenue across all brands?",
     f"SELECT s.stat_date FROM daily_stats s WHERE {LW} GROUP BY s.stat_date ORDER BY SUM(s.revenue_inr) DESC LIMIT 1"),
    ("Compare Saffra Beauty's ROAS on meta versus google last week.",
     f"SELECT c.platform, {ROAS} FROM {J} WHERE b.name='Saffra Beauty' AND c.platform IN ('meta','google') AND {LW} GROUP BY c.platform"),
    ("Which brand got the most clicks in the last 7 days?",
     f"SELECT b.name FROM {J} WHERE {LW} GROUP BY b.brand_id ORDER BY SUM(s.clicks) DESC LIMIT 1"),
    ("On which date in December 2026 did Pebble Pets have its highest total spend?",
     f"SELECT s.stat_date FROM {J} WHERE b.name='Pebble Pets' AND {DEC} GROUP BY s.stat_date ORDER BY SUM(s.spend_inr) DESC LIMIT 1"),
    ("Which product has the highest price?",
     "SELECT name FROM products ORDER BY price_inr DESC LIMIT 1"),
    ("How many products does each brand have?",
     "SELECT b.name, COUNT(*) FROM products p JOIN brands b ON b.brand_id=p.brand_id GROUP BY b.brand_id"),
    ("How much more did Neemora spend last week than the week before? Give last week's spend minus the previous week's.",
     f"SELECT SUM(CASE WHEN {LW} THEN s.spend_inr ELSE 0 END) - SUM(CASE WHEN {PW} THEN s.spend_inr ELSE 0 END) "
     f"FROM {J} WHERE b.name='Neemora'"),
    ("Which Kadak Brew creative had the highest conversion rate (purchases per click) last week?",
     f"SELECT c.name FROM {J} WHERE b.name='Kadak Brew' AND {LW} GROUP BY c.creative_id "
     "ORDER BY SUM(s.purchases) * 1.0 / SUM(s.clicks) DESC LIMIT 1"),
    ("What were the total impressions of youtube creatives in the last 30 days?",
     f"SELECT SUM(s.impressions) FROM {J} WHERE c.platform='youtube' AND s.stat_date BETWEEN '2026-11-28' AND '2026-12-27'"),
    ("Which brand had the highest revenue in November 2026?",
     f"SELECT b.name FROM {J} WHERE {NOV} GROUP BY b.brand_id ORDER BY SUM(s.revenue_inr) DESC LIMIT 1"),
    ("What percentage of last week's total spend went to meta?",
     f"SELECT 100.0 * SUM(CASE WHEN c.platform='meta' THEN s.spend_inr ELSE 0 END) / SUM(s.spend_inr) FROM {J} WHERE {LW}"),
    ("What category is the brand with the highest total spend across all dates?",
     f"SELECT b.category FROM {J} GROUP BY b.brand_id ORDER BY SUM(s.spend_inr) DESC LIMIT 1"),
    ("How many creatives had a ROAS below 1 last week?",
     f"SELECT COUNT(*) FROM (SELECT c.creative_id FROM {J} WHERE {LW} GROUP BY c.creative_id HAVING {ROAS} < 1)"),
    ("Which creative earned the most revenue last week, and which brand is it from?",
     f"SELECT c.name, b.name FROM {J} WHERE {LW} GROUP BY c.creative_id ORDER BY SUM(s.revenue_inr) DESC LIMIT 1"),
]
