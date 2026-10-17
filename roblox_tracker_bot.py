"""
Roblox AFK Tracker v3   (discord.py 2.x)
  - Roblox AFK status for many accounts (+ optional heartbeat from the cloud phone)
  - Stock watcher: Steal An Egg (eggs) and Blox Fruits (devil fruits)
  - Daily summary, uptime stats, stock history, DM / mention alerts
  - Quiet hours, repeat reminders, auto backup + restore, announcements

pip install -U discord.py aiohttp
python3 roblox_tracker_bot.py

Needs "Message Content Intent" enabled in the Discord developer portal.
First time in your server: run /setup
"""
import asyncio
import copy
import io
import json
import os
import random
import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import aiohttp
import discord
from aiohttp import web
from discord import app_commands
import collections
import typing

try:
    import yt_dlp
    HAS_YTDL = True
except ImportError:
    HAS_YTDL = False


# =====================================================================
#                         CONFIG  (edit here)
# =====================================================================
# ⚠️ SECURITY WARNING: Never expose this token publicly! Store in environment variable DISCORD_TOKEN
BOT_TOKEN = os.getenv("DISCORD_TOKEN") or "MTUzMjc1MjgxMjcwNDc5Mjc0Nw.GoGpLn.06fbXuo2UdF2j7YSIZ2T4BQKeud9LMUtRYzP8I"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or ""  # ขอรับคีย์ฟรีได้จาก https://aistudio.google.com/
HEARTBEAT_SECRET = "kx7m2qz9"         # password the phone script uses (or env HEARTBEAT_SECRET)
PUBLIC_URL = ""                       # e.g. https://my-bot.onrender.com  (Render sets RENDER_EXTERNAL_URL itself)
CHECK_INTERVAL = 60                   # seconds between status checks
HEARTBEAT_TIMEOUT = 300               # seconds of silence before "maybe frozen"
START_ACCOUNTS = {}                   # optional seed, e.g. {"main": "RobloxUsername", "alt1": 123456789}
START_WATCH = ["Mythic", "Legendary", "Secret"]    # eggs to watch (first run only) - edit to real egg names
START_FRUIT_WATCH = ["Kitsune", "Dragon", "Leopard"]  # fruits to watch (first run only)
TZ_OFFSET_HOURS = 7                   # Thailand = 7
SUMMARY_HOUR = 8                      # post the daily summary at this local hour (0-23)
REMIND_EVERY_MIN = 15                 # repeat reminder while an account is still down/frozen
REMIND_MAX = 8                        # max reminders per incident
FRUIT_RESTOCK_HOURS = 4               # normal Blox Fruits dealer rotation (estimate shown in /fruits)
# =====================================================================

BOT_TOKEN = os.getenv("DISCORD_TOKEN") or BOT_TOKEN
HEARTBEAT_SECRET = os.getenv("HEARTBEAT_SECRET") or HEARTBEAT_SECRET
PUBLIC_URL = (PUBLIC_URL or os.getenv("RENDER_EXTERNAL_URL", "")).rstrip("/")
PORT = int(os.getenv("PORT", "8080"))

DATA_FILE = Path(__file__).with_name("tracker_data.json")
CAT_NAME = "🥚 Roblox Tracker"
CH_STATUS, CH_STOCK, CH_FRUIT = "afk-status", "egg-stock", "fruit-stock"
CH_ALERTS, CH_NEWS, CH_BACKUP = "afk-alerts", "tracker-news", "tracker-backup"
CHANNEL_NAMES = {"status": CH_STATUS, "stock": CH_STOCK, "fruit": CH_FRUIT,
                 "alerts": CH_ALERTS, "news": CH_NEWS, "backup": CH_BACKUP}
ROLE_NAME = "Egg Ping"
TIMEOUT = aiohttp.ClientTimeout(total=15)

GREEN, YELLOW, RED, BLUE, GOLD, GRAY, ORANGE = 0x57F287, 0xFEE75C, 0xED4245, 0x5865F2, 0xF1C40F, 0x95A5A6, 0xE67E22

FEEDS = {
    "egg": {"label": "🥚 Steal An Egg", "short": "ไข่", "ch": "stock", "watch": "watch", "color": GOLD},
    "fruit": {"label": "🍎 Blox Fruits", "short": "ผลปีศาจ", "ch": "fruit", "watch": "fruit_watch", "color": ORANGE},
}
FEED_CHOICES = [app_commands.Choice(name="🥚 ไข่ (Steal An Egg)", value="egg"),
                app_commands.Choice(name="🍎 ผลปีศาจ (Blox Fruits)", value="fruit")]

# Blox Fruits list. Edit here if the game adds/renames fruits.

# Steal An Egg (ขโมยไข่) Database
EGGS_DATA = {
    "Secret Egg": {
        "rarity": "Secret", "color": 0x2C3E50, "rate": "< 0.01%",
        "desc": "ไข่ลับสุดยอดที่หายากที่สุดในเกม มีโอกาสฟักได้สัตว์เลี้ยงระดับ Secret พลังมหาศาล",
        "emoji": "🖤"
    },
    "Void Egg": {
        "rarity": "Secret", "color": 0x4834D4, "rate": "~ 0.05%",
        "desc": "ไข่มิติแห่งความว่างเปล่า สัตว์เลี้ยงมีความสามารถวาร์ปและดูดไอเทมรอบข้าง",
        "emoji": "🔮"
    },
    "Dragon Egg": {
        "rarity": "Mythic", "color": 0xEB4D4B, "rate": "~ 0.1%",
        "desc": "ไข่มังกรเพลิง ฟักออกมาเป็นสัตว์เลี้ยงสายโจมตีและเพิ่มความเร็วในการวิ่งขโมยไข่",
        "emoji": "🐲"
    },
    "Mythic Egg": {
        "rarity": "Mythic", "color": 0xED4245, "rate": "~ 0.5%",
        "desc": "ไข่ระดับมายา สัตว์เลี้ยงมีบัฟเพิ่มตัวคูณเงินและพลังป้องกันจากการถูกผู้เล่นอื่นโจมตี",
        "emoji": "🔴"
    },
    "Diamond Egg": {
        "rarity": "Legendary", "color": 0x00D2D3, "rate": "~ 1.5%",
        "desc": "ไข่เพชรประกาย สัตว์เลี้ยงช่วยเพิ่มอัตราการดรอปไอเทมพิเศษ",
        "emoji": "💎"
    },
    "Golden Egg": {
        "rarity": "Legendary", "color": 0xF1C40F, "rate": "~ 3.0%",
        "desc": "ไข่ทองคำ สัตว์เลี้ยงเพิ่มค่าเงินทองและโบนัสทุกครั้งที่นำไข่กลับฐานสำเร็จ",
        "emoji": "🟡"
    },
    "Legendary Egg": {
        "rarity": "Legendary", "color": 0xE67E22, "rate": "~ 5.0%",
        "desc": "ไข่ระดับตำนาน สัตว์เลี้ยงระดับสูงที่ช่วยให้ผู้เล่นฟาร์มได้ไวขึ้นอย่างมาก",
        "emoji": "🟠"
    },
    "Cyber Egg": {
        "rarity": "Rare", "color": 0x0984E3, "rate": "~ 12.0%",
        "desc": "ไข่ไซเบอร์ไฮเทค มีสกิลสปีดบูสต์ระยะสั้นสำหรับวิ่งหนีศัตรู",
        "emoji": "🤖"
    },
    "Bug Egg": {
        "rarity": "Rare", "color": 0x6AB04C, "rate": "~ 15.0%",
        "desc": "ไข่แมลง สัตว์เลี้ยงตัวเล็กแต่เพิ่มความคล่องตัวในการกระโดดข้ามสิ่งกีดขวาง",
        "emoji": "🐛"
    }
}

FRUITS_DATA = {
    "Rocket": {
        "rarity": "Common", "type": "Natural", "beli": "$5,000", "robux": "50 Robux", "awakened": "ไม่มี",
        "desc": "ผลเริ่มต้นราคาประหยัดที่สุด มีสกิลพุ่งตัวและยิงจรวดมิสไซล์",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Rocket_Fruit.png"
    },
    "Spin": {
        "rarity": "Common", "type": "Natural", "beli": "$7,500", "robux": "75 Robux", "awakened": "ไม่มี",
        "desc": "ผลใบพัด บินร่อนกลางอากาศและหมุนตัวสร้างลมพายุเฉือนศัตรู",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Spin_Fruit.png"
    },
    "Chop": {
        "rarity": "Common", "type": "Natural", "beli": "$30,000", "robux": "100 Robux", "awakened": "ไม่มี",
        "desc": "ผลแยกส่วน ร่างกายป้องกันดาเมจจากดาบได้ 100% เหมาะสำหรับฟาร์มช่วงต้น",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Chop_Fruit.png"
    },
    "Spring": {
        "rarity": "Common", "type": "Natural", "beli": "$60,000", "robux": "180 Robux", "awakened": "ไม่มี",
        "desc": "ผลสปริง กระโดดสูง ชาร์จพลังสปริงพุ่งชนสร้างความเสียหายอย่างรวดเร็ว",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Spring_Fruit.png"
    },
    "Bomb": {
        "rarity": "Common", "type": "Natural", "beli": "$80,000", "robux": "220 Robux", "awakened": "ไม่มี",
        "desc": "ผลระเบิด สกิลระเบิดตัวเองสร้างดาเมจมหาศาลเป็นวงกว้าง",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Bomb_Fruit.png"
    },
    "Smoke": {
        "rarity": "Common", "type": "Elemental", "beli": "$100,000", "robux": "250 Robux", "awakened": "ไม่มี",
        "desc": "ผลควัน สายโรเกียราคาถูกสุด มอนสเตอร์ทั่วไปตีไม่เข้าถ้าไม่มีฮาคิ บินไว",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Smoke_Fruit.png"
    },
    "Spike": {
        "rarity": "Common", "type": "Natural", "beli": "$180,000", "robux": "380 Robux", "awakened": "ไม่มี",
        "desc": "ผลหนาม ปล่อยห่าฝนหนามระยะไกล และกลิ้งเป็นลูกบอลหนามทับศัตรู",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Spike_Fruit.png"
    },
    "Flame": {
        "rarity": "Uncommon", "type": "Elemental", "beli": "$250,000", "robux": "550 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลไฟ สายโรเกียยอดนิยมสำหรับมือใหม่ ฟาร์มดี มีเอฟเฟกต์ไฟเผา และสามารถปลุกพลังได้",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Flame_Fruit.png"
    },
    "Falcon": {
        "rarity": "Uncommon", "type": "Beast", "beli": "$300,000", "robux": "650 Robux", "awakened": "ไม่มี",
        "desc": "ผลเหยี่ยว สายโซออน เพิ่ม Max HP เพิ่มความเร็วในการเคลื่อนที่และกระพือปีกบิน",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Falcon_Fruit.png"
    },
    "Ice": {
        "rarity": "Uncommon", "type": "Elemental", "beli": "$350,000", "robux": "750 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลน้ำแข็ง สายโรเกีย วิ่งแช่แข็งบนผิวน้ำได้ มีดาบน้ำแข็งและสกิลสตั้นแช่แข็งนานมาก ยอดนิยมทั้ง PvP และฟาร์ม",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Ice_Fruit.png"
    },
    "Sand": {
        "rarity": "Uncommon", "type": "Elemental", "beli": "$420,000", "robux": "850 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลทราย สายโรเกีย สกิลดูดเลือด ดูดความชื้น และสตั้นดึงศัตรู เมื่อปลุกพลังแล้วมีดาเมจรุนแรงมาก",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Sand_Fruit.png"
    },
    "Dark": {
        "rarity": "Uncommon", "type": "Elemental", "beli": "$500,000", "robux": "950 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลความมืด สายโรเกีย หลุมดำดูดและสตั้นเป้าหมาย เป็นราชาคอมโบของสายดาบและสายปืน",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Dark_Fruit.png"
    },
    "Diamond": {
        "rarity": "Uncommon", "type": "Natural", "beli": "$600,000", "robux": "1,000 Robux", "awakened": "ไม่มี",
        "desc": "ผลเพชร เคลือบผิวกายด้วยเพชรลดดาเมจจากการโจมตี 25% และมีสกิลแสงสะท้อนตาบอด",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Diamond_Fruit.png"
    },
    "Light": {
        "rarity": "Rare", "type": "Elemental", "beli": "$650,000", "robux": "1,100 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลแสง ราชาแห่งการฟาร์มโลก 1 บินไวที่สุดในเกม มีดาบแสงโจมตีมอนสเตอร์เร็วและแรง",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Light_Fruit.png"
    },
    "Rubber": {
        "rarity": "Rare", "type": "Natural", "beli": "$750,000", "robux": "1,200 Robux", "awakened": "ไม่มี",
        "desc": "ผลยาง ภูมิคุ้มกันกระสุนและสายฟ้า 100% สกิลเกียร์สองเพิ่มความเร็วและระยะหมัดยางยืด",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Rubber_Fruit.png"
    },
    "Barrier": {
        "rarity": "Rare", "type": "Natural", "beli": "$800,000", "robux": "1,250 Robux", "awakened": "ไม่มี",
        "desc": "ผลบาเรีย ก่อสร้างกำแพงแก้ว บันไดลอยฟ้า และกล่องขังศัตรู บล็อกดาเมจได้สมบูรณ์แบบ",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Barrier_Fruit.png"
    },
    "Ghost": {
        "rarity": "Rare", "type": "Natural", "beli": "$940,000", "robux": "1,275 Robux", "awakened": "ไม่มี",
        "desc": "ผลผี (รีเวิร์กจาก Revive) เมื่อตายจะฟื้นคืนชีพฟรี 1 ครั้งทันที พร้อมปล่อยลูกสมุนผีช่วยโจมตี",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Ghost_Fruit.png"
    },
    "Magma": {
        "rarity": "Rare", "type": "Elemental", "beli": "$960,000", "robux": "1,300 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลแมกม่า ดาเมจต่อวินาที (DPS) สูงที่สุดในเกมเมื่อปลุกพลังแล้ว เดินบนน้ำได้ ยืนหนึ่งเรื่องลงดันเจี้ยนและล่า Sea Beast",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Magma_Fruit.png"
    },
    "Quake": {
        "rarity": "Legendary", "type": "Natural", "beli": "$1,000,000", "robux": "1,500 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลสั่นสะเทือน พลังทำลายกว้างขวาง สร้างคลื่นสึนามิและแผ่นดินไหวทำลายล้าง",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Quake_Fruit.png"
    },
    "Buddha": {
        "rarity": "Legendary", "type": "Beast", "beli": "$1,200,000", "robux": "1,650 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลพระ ราชาแห่งการฟาร์มโลก 2 และ 3 แปลงร่างเป็นพระยักษ์สีทอง ตีมอนระยะไกล และลดดาเมจลง 50%",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Buddha_Fruit.png"
    },
    "Love": {
        "rarity": "Legendary", "type": "Natural", "beli": "$1,300,000", "robux": "1,700 Robux", "awakened": "ไม่มี",
        "desc": "ผลความรัก ขี่นกฟลามิงโก้บินบนฟ้าได้ เสกเพื่อนซี้ Besto Friendo ออกมาช่วยยิงศัตรู",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Love_Fruit.png"
    },
    "Spider": {
        "rarity": "Legendary", "type": "Natural", "beli": "$1,500,000", "robux": "1,800 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลใยแมงมุม โหนใยข้ามเกาะได้ เมื่อตื่นแล้วมีสกิลสไนเปอร์ใยความร้อนระยะไกลที่แรงมาก",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Spider_Fruit.png"
    },
    "Sound": {
        "rarity": "Legendary", "type": "Natural", "beli": "$1,700,000", "robux": "1,900 Robux", "awakened": "ไม่มี",
        "desc": "ผลเสียง มีสกิลเปิดแผ่นคอนเสิร์ตบัฟเพิ่มเกราะ เพิ่มความเร็ว และยิงคลื่นเสียงระเบิดเป็นจังหวะ",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Sound_Fruit.png"
    },
    "Phoenix": {
        "rarity": "Legendary", "type": "Beast", "beli": "$1,800,000", "robux": "2,000 Robux", "awakened": "มี (Advanced Raid)",
        "desc": "ผลนกฟีนิกซ์ อสูรเพลิงสีคราม ฮีลฟื้นฟูเลือดตัวเองและเพื่อนได้ บินได้รวดเร็ว",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Phoenix_Fruit.png"
    },
    "Portal": {
        "rarity": "Legendary", "type": "Natural", "beli": "$1,900,000", "robux": "2,000 Robux", "awakened": "ไม่มี",
        "desc": "ผลประตู วาร์ปไปเกาะไหนก็ได้ทันที มุดมิติล่องหนหลบสกิล และเป็นราชาคอมโบสายดาบอันดับ 1",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Portal_Fruit.png"
    },
    "Rumble": {
        "rarity": "Legendary", "type": "Elemental", "beli": "$2,100,000", "robux": "2,100 Robux", "awakened": "มี (ตื่นได้ผ่าน Raid)",
        "desc": "ผลสายฟ้า สายโรเกีย สตั้นนานที่สุด เทเลพอร์ตได้ 3 ครั้ง คอมโบง่ายและทรงพลังมาก",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Rumble_Fruit.png"
    },
    "Pain": {
        "rarity": "Legendary", "type": "Natural", "beli": "$2,300,000", "robux": "2,200 Robux", "awakened": "ไม่มี",
        "desc": "ผลอุ้งเท้าหมี ยิงกระสุนอัดลมความเร็วแสง ผลักศัตรูปลิวไกลและระเบิดสร้างคลื่นกระแทก",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Pain_Fruit.png"
    },
    "Blizzard": {
        "rarity": "Legendary", "type": "Elemental", "beli": "$2,400,000", "robux": "2,250 Robux", "awakened": "ไม่มี",
        "desc": "ผลพายุหิมะ สายโรเกีย วงพายุหิมะรอบตัวทำดาเมจต่อเนื่องและสตั้นมอนสเตอร์โดยอัตโนมัติ",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Blizzard_Fruit.png"
    },
    "Gravity": {
        "rarity": "Mythical", "type": "Natural", "beli": "$2,500,000", "robux": "2,300 Robux", "awakened": "ไม่มี",
        "desc": "ผลแรงโน้มถ่วง ดึงดูดอุกกาบาตยักษ์จากอวกาศถล่มศัตรู AOE กว้างมาก",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Gravity_Fruit.png"
    },
    "Mammoth": {
        "rarity": "Mythical", "type": "Beast", "beli": "$2,700,000", "robux": "2,350 Robux", "awakened": "ไม่มี",
        "desc": "ผลแมมมอธ แปลงร่างเป็นช้างโบราณยักษ์ วิ่งชนสตั้นต่อเนื่องไม่หยุด และลดดาเมจที่ได้รับ",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Mammoth_Fruit.png"
    },
    "T-Rex": {
        "rarity": "Mythical", "type": "Beast", "beli": "$2,700,000", "robux": "2,350 Robux", "awakened": "ไม่มี",
        "desc": "ผลทีเร็กซ์ ไดโนเสาร์นักล่า เกจความโกรธ กัดติดสถานะเลือดไหล และคำรามสตั้นรอบทิศ",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/T-Rex_Fruit.png"
    },
    "Dough": {
        "rarity": "Mythical", "type": "Elemental (Special)", "beli": "$2,800,000", "robux": "2,400 Robux", "awakened": "มี (Advanced Raid)",
        "desc": "ผลโมจิ ราชาคอมโบ PvP อันดับต้นๆ สกิลจับทุ่มพื้น ล็อคเป้าหมาย และหมัดโมจิรัวที่หลบยากมาก",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Dough_Fruit.png"
    },
    "Shadow": {
        "rarity": "Mythical", "type": "Natural", "beli": "$2,900,000", "robux": "2,425 Robux", "awakened": "ไม่มี",
        "desc": "ผลเงา สะสมเกจ Umbra ปล่อยค้างคาวดูดเลือดและระเบิดเงามืดทำลายล้าง",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Shadow_Fruit.png"
    },
    "Venom": {
        "rarity": "Mythical", "type": "Natural", "beli": "$3,000,000", "robux": "2,450 Robux", "awakened": "ไม่มี",
        "desc": "ผลพิษ กลายร่างเป็นไฮดราพิษสามหัว ปล่อยหมอกพิษและน้ำลายพิษกัดกร่อนพลังชีวิตศัตรูเร็วที่สุด",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Venom_Fruit.png"
    },
    "Control": {
        "rarity": "Mythical", "type": "Natural", "beli": "$3,200,000", "robux": "2,500 Robux", "awakened": "ไม่มี",
        "desc": "ผลผ่าตัด กางอาณาเขต ROOM ตัดอาคารและสิ่งก่อสร้าง ยกเรือยกหินทุ่มใส่ศัตรูอย่างอิสระ",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Control_Fruit.png"
    },
    "Gas": {
        "rarity": "Mythical", "type": "Elemental", "beli": "$3,200,000", "robux": "2,500 Robux", "awakened": "ไม่มี",
        "desc": "ผลแก๊ส สายโรเกีย ก่อกวนศัตรูด้วยก๊าซพิษ จุดชนวนระเบิด และสร้างพื้นที่ไร้ออกซิเจน",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Gas_Fruit.png"
    },
    "Spirit": {
        "rarity": "Mythical", "type": "Natural", "beli": "$3,400,000", "robux": "2,550 Robux", "awakened": "ไม่มี",
        "desc": "ผลวิญญาณ ควบคุมวิญญาณคู่เพลิงและเยือกแข็ง บัฟความเร็ว แช่แข็ง และยิงบีมวิญญาณขนาดใหญ่",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Spirit_Fruit.png"
    },
    "Dragon": {
        "rarity": "Mythical", "type": "Beast", "beli": "$5,000,000", "robux": "2,600 Robux", "awakened": "ไม่มี",
        "desc": "ผลมังกร ราชาแห่งสัตว์อสูร กลายร่างเป็นมังกรยักษ์ บินพ่นลำแสงเพลิง เกราะหนาป้องกันดาเมจมหาศาล",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Dragon_Fruit.png"
    },
    "Leopard": {
        "rarity": "Mythical", "type": "Beast", "beli": "$5,000,000", "robux": "3,000 Robux", "awakened": "ไม่มี",
        "desc": "ผลเสือดาว อสูรนักสู้ความเร็วสูง แปลงร่างเสือดาว โจมตีและเคลื่อนไหวต่อเนื่องไวที่สุดในเกม",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Leopard_Fruit.png"
    },
    "Kitsune": {
        "rarity": "Mythical", "type": "Beast", "beli": "$8,000,000", "robux": "4,000 Robux", "awakened": "ไม่มี",
        "desc": "ผลจิ้งจอกเก้าหาง ผลที่แพงและหายากที่สุด วิ่งบนผิวน้ำได้โดยไม่ต้องกลัวจม ไฟจิ้งจอกและกรงเล็บสังหารรุนแรง",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Kitsune_Fruit.png"
    },
    "Yeti": {
        "rarity": "Mythical", "type": "Beast", "beli": "$8,000,000", "robux": "4,000 Robux", "awakened": "ไม่มี",
        "desc": "ผลเยติ อสูรยักษ์หิมะโบราณ พลังกล้ามเนื้อทำลายล้างสูงและคลื่นกระแทกเยือกแข็ง",
        "image": "https://blox-fruits.fandom.com/wiki/Special:FilePath/Yeti_Fruit.png"
    }
}
FRUITS = {name: d["rarity"] for name, d in FRUITS_DATA.items()}

# Market Trading Values (in Millions) & Beli Values for Blox Fruits Trade Calculator (/trade)
FRUIT_TRADE_VALUES = {
    "Rocket": (0.005, 5000), "Spin": (0.007, 7500), "Chop": (0.03, 30000), "Spring": (0.06, 60000),
    "Bomb": (0.08, 80000), "Smoke": (0.1, 100000), "Spike": (0.18, 180000),
    "Flame": (0.25, 250000), "Falcon": (0.3, 300000), "Ice": (0.75, 350000), "Sand": (0.42, 420000),
    "Dark": (0.5, 500000), "Diamond": (0.6, 600000),
    "Light": (1.0, 650000), "Rubber": (0.75, 750000), "Barrier": (0.8, 800000), "Ghost": (0.9, 940000),
    "Magma": (1.5, 960000),
    "Quake": (1.0, 1000000), "Buddha": (8.0, 1200000), "Love": (1.5, 1300000), "Spider": (1.5, 1500000),
    "Sound": (3.0, 1700000), "Phoenix": (2.2, 1800000), "Portal": (8.0, 1900000), "Rumble": (7.0, 2100000),
    "Pain": (2.0, 2300000), "Blizzard": (5.0, 2400000),
    "Gravity": (2.0, 2500000), "Mammoth": (12.0, 2700000), "T-Rex": (20.0, 2700000),
    "Dough": (25.0, 2800000), "Shadow": (6.0, 2900000), "Venom": (9.0, 3000000),
    "Control": (8.0, 3200000), "Gas": (65.0, 3200000), "Spirit": (10.0, 3400000),
    "Dragon": (180.0, 5000000), "Leopard": (45.0, 5000000), "Kitsune": (130.0, 8000000),
    "Yeti": (120.0, 8000000),
}

RARITY_COLORS = {"Mythical": RED, "Legendary": ORANGE, "Rare": BLUE, "Uncommon": GREEN, "Common": GRAY}
FRUIT_ALIAS = {"blade": "Chop", "lightning": "Rumble", "eagle": "Falcon",
               "trex": "T-Rex", "t rex": "T-Rex", "t-rex": "T-Rex"}
# common English words: only count them when written with a capital letter (e.g. "Light", not "light")
AMBIG = {"light", "dark", "love", "pain", "sound", "ice", "spin", "spring", "spirit", "control",
         "barrier", "quake", "smoke", "flame", "sand", "bomb", "spike", "ghost", "gas", "rocket",
         "portal", "shadow", "diamond", "rubber", "creation", "blade", "eagle", "lightning", "chop"}
RARITY_ORDER = ["Mythical", "Legendary", "Rare", "Uncommon", "Common"]
RARITY_EMOJI = {"Mythical": "🔴", "Legendary": "🟠", "Rare": "🔵", "Uncommon": "🟢", "Common": "⚪"}

_FRUIT_KEYS = {n.lower(): n for n in FRUITS}
_FRUIT_KEYS.update(FRUIT_ALIAS)
_FRUIT_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(k) for k in sorted(_FRUIT_KEYS, key=len, reverse=True)) + r")(?![A-Za-z])",
    re.I)

ANNOUNCE_KINDS = {"announce": ("📢 ประกาศ", BLUE), "update": ("🆕 อัปเดต", GREEN),
                  "event": ("🎉 กิจกรรม", GOLD), "maint": ("🛠️ ปรับปรุงระบบ", RED)}


# ---------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------
DEFAULT = {
    "accounts": {},          # name -> {"user_id": int, "username": str}
    "watch": [],             # egg keywords
    "fruit_watch": [],       # fruit keywords
    "channels": {},          # status / stock / fruit / alerts / news / backup -> channel id
    "role_id": 0,
    "dashboard_msg": 0,
    "feeds": {},             # egg / fruit -> {"text", "time", "seen": {kw: ts}}
    "mute_until": 0,
    "quiet": {"on": False, "start": 23, "end": 7},
    "subs": {},              # user id -> [{"feed", "kw", "mode"}]
    "history": [],           # [{"t", "feed", "items", "hits"}]
    "days": {},              # "YYYY-MM-DD" -> {"acct": {name: {...}}, "hits": {...}, "stocks": n}
    "life": {},              # name -> {"drops", "freezes", "in_game", "longest"}
    "scheduled": [],         # announcements waiting to be posted
    "last_summary_day": "",
    "last_backup_day": "",
}


def ensure_feeds(d: dict):
    fs = d.setdefault("feeds", {})
    for f in FEEDS:
        x = fs.setdefault(f, {})
        x.setdefault("text", "")
        x.setdefault("time", 0)
        x.setdefault("seen", {})


def load_data() -> dict:
    d = copy.deepcopy(DEFAULT)
    loaded = {}
    first_run = not DATA_FILE.exists()
    if not first_run:
        try:
            obj = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                loaded = obj
                d.update(loaded)
        except Exception:
            loaded = {}
    ensure_feeds(d)
    if "last_stock_text" in loaded:  # upgrade from v2
        d["feeds"]["egg"] = {"text": loaded.get("last_stock_text", ""),
                             "time": loaded.get("last_stock_time", 0),
                             "seen": loaded.get("egg_last_seen", {})}
    for k in ("last_stock_text", "last_stock_time", "egg_last_seen"):
        d.pop(k, None)
    if first_run:
        d["watch"] = list(START_WATCH)
    if first_run or "fruit_watch" not in loaded:
        d["fruit_watch"] = list(START_FRUIT_WATCH)
    return d


data = load_data()


def save():
    try:
        DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print("save failed:", e)


def apply_backup(obj) -> bool:
    """Load a backup dict into `data`. Returns False if it does not look like a tracker backup."""
    if not isinstance(obj, dict) or not isinstance(obj.get("accounts"), dict):
        return False
    for k, default in DEFAULT.items():
        if k not in obj:
            continue
        v = obj[k]
        num = isinstance(default, (int, float)) and not isinstance(default, bool) and isinstance(v, (int, float))
        if isinstance(v, type(default)) or num:
            data[k] = v
    ensure_feeds(data)
    return True


# runtime state (not saved)
rt: dict = {}
avatar_cache: dict = {}
alert_cd: dict = {}
poll_lock = None      # created in setup_hook (inside the running loop)
boot_done = None
last_refresh = 0.0


def get_rt(name: str) -> dict:
    return rt.setdefault(name, {"ptype": None, "loc": "", "since": 0.0, "last_poll": 0.0,
                                "hb": 0.0, "hb_info": "", "hb_stale": False,
                                "problem_since": 0.0, "last_remind": 0.0, "reminded": 0})


# ---------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------
def dur(s: float) -> str:
    s = int(max(0, s))
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, _ = divmod(s, 60)
    if d:
        return f"{d} วัน {h} ชม."
    if h:
        return f"{h} ชม. {m} นาที"
    if m:
        return f"{m} นาที"
    return f"{s} วินาที"


def ago(ts: float) -> str:
    return "ยังไม่เคยเห็น" if not ts else f"{dur(time.time() - ts)}ที่แล้ว"


def now_local() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=TZ_OFFSET_HOURS)


def day_key(dt: Optional[datetime] = None) -> str:
    return (dt or now_local()).strftime("%Y-%m-%d")


def acct_day(name: str, key: Optional[str] = None) -> dict:
    d = data["days"].setdefault(key or day_key(), {"acct": {}, "hits": {}, "stocks": 0})
    return d["acct"].setdefault(name, {"in_game": 0, "drops": 0, "freezes": 0})


def day_stats(key: Optional[str] = None) -> dict:
    return data["days"].setdefault(key or day_key(), {"acct": {}, "hits": {}, "stocks": 0})


def life_stats(name: str) -> dict:
    return data["life"].setdefault(name, {"drops": 0, "freezes": 0, "in_game": 0, "longest": 0})


def prune_days(keep: int = 14):
    keys = sorted(data["days"])
    for k in keys[:-keep]:
        data["days"].pop(k, None)


def acct_state(name: str):
    r = get_rt(name)
    if r["hb"] and r["hb_stale"]:
        return "🟡", "อาจค้าง (heartbeat เงียบ)"
    return {
        2: ("🟢", "อยู่ในเกม"),
        1: ("🟠", "ออนไลน์ แต่ไม่ได้อยู่ในเกม"),
        0: ("🔴", "ออฟไลน์"),
        3: ("🔵", "อยู่ใน Studio"),
    }.get(r["ptype"], ("⚪", "ไม่ทราบสถานะ"))


def in_quiet() -> bool:
    q = data["quiet"]
    if not q.get("on"):
        return False
    h, s, e = now_local().hour, int(q.get("start", 23)), int(q.get("end", 7))
    return (s <= h < e) if s < e else (h >= s or h < e)


def manual_muted() -> bool:
    return time.time() < data["mute_until"]


def is_muted() -> bool:
    return manual_muted() or in_quiet()


def message_text(msg: discord.Message) -> str:
    parts = [msg.content or ""]
    for e in msg.embeds:
        if e.title:
            parts.append(e.title)
        if e.description:
            parts.append(e.description)
        for f in e.fields:
            parts.append(f"{f.name}: {f.value}")
    return "\n".join(p for p in parts if p).strip()


# ---------------------------------------------------------------------
# stock parsing / formatting
# ---------------------------------------------------------------------
_CUSTOM_EMOJI = re.compile(r"<a?:\w+:\d+>")
_UNI_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")
_QTY_TAIL = re.compile(r"(?:[:|=]|\s[x×]|×|\(|\s-\s|\s[–—]\s)\s*[x×]?\s*(\d[\d,]*)\s*\)?\s*(?:[x×]|pcs)?\s*$", re.I)
_QTY_HEAD = re.compile(r"^(\d+)\s*[x×]\s*(.+)$", re.I)
_SKIP_START = ("stock", "restock", "next", "updated", "last", "current", "refresh", "time", "timer", "note",
               "prediction")


def parse_items(text: str):
    """Best-effort list of (name, qty) from a stock message, one item per line."""
    out = []
    for raw in text.splitlines():
        line = _CUSTOM_EMOJI.sub("", raw)
        line = _UNI_EMOJI.sub("", line)
        line = re.sub(r"[*_`~>#]", "", line).strip(" \t-•·▪●○◦►▶→")
        low = line.lower()
        if not line or len(line) > 80 or "http" in low or line.endswith(":"):
            continue
        if low.startswith(_SKIP_START) or low.endswith("stock"):
            continue
        qty = None
        m = _QTY_HEAD.match(line)
        if m:
            qty, name = int(m.group(1)), m.group(2)
        else:
            m = _QTY_TAIL.search(line)
            if m:
                qty, name = int(m.group(1).replace(",", "")), line[:m.start()]
            else:
                name = line
        name = name.strip(" :|-–—()")
        if not (2 <= len(name) <= 40) or not re.search(r"[A-Za-z]", name):
            continue
        out.append((name, qty))
        if len(out) >= 30:
            break
    return out


def parse_fruits(text: str):
    seen = []
    for m in _FRUIT_RE.finditer(text):
        raw = m.group(1)
        key = raw.lower()
        if raw == key and key in AMBIG:
            continue
        name = _FRUIT_KEYS[key]
        if name not in seen:
            seen.append(name)
    return seen


def extract_items(feed: str, text: str):
    if feed == "fruit":
        return [(n, None) for n in parse_fruits(text)]
    return parse_items(text)


def looks_like_list(items) -> bool:
    return len(items) >= 2 and all(len(n.split()) <= 6 for n, _ in items)


def kw_match(feed: str, kw: str, low: str, items) -> bool:
    k = kw.lower().strip()
    if not k:
        return False
    if feed == "fruit":
        k = FRUIT_ALIAS.get(k, k).lower()
        return any(k in n.lower() for n, _ in items)
    return any(k in n.lower() for n, _ in items) or k in low


def find_hits(feed: str, text: str, items):
    low = text.lower()
    return [kw for kw in data[FEEDS[feed]["watch"]] if kw_match(feed, kw, low, items)]


def fmt_stock(feed: str, text: str, items, hit_kws=()) -> str:
    hl = [FRUIT_ALIAS.get(k.lower(), k).lower() if feed == "fruit" else k.lower() for k in hit_kws]

    def b(name: str) -> str:
        return f"**{name}**" if any(h in name.lower() for h in hl) else name

    if feed == "fruit" and items:
        groups = {}
        for n, _ in items:
            groups.setdefault(FRUITS.get(n, "?"), []).append(n)
        lines = [f"{RARITY_EMOJI[r]} **{r}**: " + ", ".join(b(n) for n in groups[r])
                 for r in RARITY_ORDER if r in groups]
        return "\n".join(lines)
    if feed == "egg" and looks_like_list(items):
        return "\n".join(f"• {b(n)}" + (f" ×{q}" if q else "") for n, q in items)
    return text[:3500]



def get_next_dealer_restock_ts() -> int:
    """Blox Fruits dealer rotates every 4 hours: 00:00, 04:00, 08:00, 12:00, 16:00, 20:00 UTC"""
    now_utc = datetime.now(timezone.utc)
    curr_hour = now_utc.hour
    next_hour = ((curr_hour // 4) + 1) * 4
    restock_dt = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=(next_hour - curr_hour))
    return int(restock_dt.timestamp())


# Anti-Nuke state (recent deletions/bans in last 15s)
recent_channel_deletions = collections.deque()
recent_member_bans = collections.deque()


class GuildMusicQueue:
    def __init__(self):
        self.queue: List[Dict[str, Any]] = []
        self.current: Optional[Dict[str, Any]] = None
        self.voice_client: Optional[discord.VoiceClient] = None
        self.is_playing: bool = False


music_players: Dict[int, GuildMusicQueue] = {}


def get_music_player(guild_id: int) -> GuildMusicQueue:
    if guild_id not in music_players:
        music_players[guild_id] = GuildMusicQueue()
    return music_players[guild_id]

def feed_of_channel(ch_id: int) -> Optional[str]:
    for f, meta in FEEDS.items():
        if data["channels"].get(meta["ch"], 0) == ch_id:
            return f
    return None


# ---------------------------------------------------------------------
# bot
# ---------------------------------------------------------------------
intents = discord.Intents.default()
intents.message_content = True
intents.members = True


class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.session: Optional[aiohttp.ClientSession] = None
        self.csrf = ""

    async def setup_hook(self):
        global poll_lock, boot_done
        poll_lock = asyncio.Lock()
        boot_done = asyncio.Event()
        self.session = aiohttp.ClientSession()
        self.add_view(DashView())
        self.add_view(TicketLaunchView())
        self.add_view(TicketCloseView())
        self.add_view(VerifyView())
        await self.tree.sync()
        asyncio.create_task(start_web())
        asyncio.create_task(monitor_loop())
        if START_ACCOUNTS:
            asyncio.create_task(seed_accounts())


bot = Bot()


# ---------------------------------------------------------------------
# Roblox API
# ---------------------------------------------------------------------
async def fetch_presences(user_ids: list):
    """Return {user_id: (presence_type, location)} or None on failure."""
    url = "https://presence.roblox.com/v1/presence/users"
    for _ in range(2):
        headers = {"x-csrf-token": bot.csrf} if bot.csrf else {}
        try:
            async with bot.session.post(url, json={"userIds": user_ids}, headers=headers, timeout=TIMEOUT) as r:
                if r.status == 403 and "x-csrf-token" in r.headers:
                    bot.csrf = r.headers["x-csrf-token"]
                    continue
                if r.status != 200:
                    return None
                j = await r.json()
                return {p["userId"]: (int(p.get("userPresenceType", 0)), p.get("lastLocation") or "")
                        for p in j.get("userPresences", [])}
        except Exception:
            return None
    return None


async def resolve_user(text: str):
    """username or numeric id -> (id, username) or None"""
    text = text.strip().lstrip("@")
    try:
        if text.isdigit():
            async with bot.session.get(f"https://users.roblox.com/v1/users/{int(text)}", timeout=TIMEOUT) as r:
                if r.status != 200:
                    return None
                j = await r.json()
                return j["id"], j["name"]
        async with bot.session.post("https://users.roblox.com/v1/usernames/users",
                                    json={"usernames": [text], "excludeBannedUsers": False}, timeout=TIMEOUT) as r:
            if r.status != 200:
                return None
            d = (await r.json()).get("data") or []
            return (d[0]["id"], d[0]["name"]) if d else None
    except Exception:
        return None


async def avatar_url(user_id: int) -> Optional[str]:
    if user_id in avatar_cache:
        return avatar_cache[user_id]
    try:
        url = (f"https://thumbnails.roblox.com/v1/users/avatar-headshot"
               f"?userIds={user_id}&size=150x150&format=Png")
        async with bot.session.get(url, timeout=TIMEOUT) as r:
            if r.status == 200:
                u = (await r.json())["data"][0].get("imageUrl")
                avatar_cache[user_id] = u
                return u
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------
# embeds / dashboard
# ---------------------------------------------------------------------
def dashboard_embed() -> discord.Embed:
    accts = data["accounts"]
    emb = discord.Embed(title="📊 แดชบอร์ด AFK", timestamp=discord.utils.utcnow())
    if not accts:
        emb.description = "ยังไม่มีบัญชี\nเพิ่มด้วย `/account add`"
        emb.color = GRAY
        return emb
    ok = 0
    for i, (name, a) in enumerate(accts.items()):
        emoji, label = acct_state(name)
        r = get_rt(name)
        ok += emoji == "🟢"
        if i >= 20:
            continue
        lines = [f"{emoji} **{label}**"]
        if r["ptype"] == 2:
            if r["loc"]:
                lines.append(f"📍 {r['loc']}")
            if r["since"]:
                lines.append(f"⏱️ อยู่มา {dur(time.time() - r['since'])}")
        lines.append(f"💓 {ago(r['hb'])}" if r["hb"] else "💓 ไม่ได้ใช้ heartbeat")
        emb.add_field(name=f"{name}  (@{a['username']})", value="\n".join(lines), inline=True)
    emb.description = f"🟢 อยู่ในเกม **{ok}/{len(accts)}** บัญชี"
    emb.color = GREEN if ok == len(accts) else (YELLOW if ok else RED)
    stock_lines = []
    for f, meta in FEEDS.items():
        t = data["feeds"][f]["time"]
        stock_lines.append(f"{meta['label']}: {ago(t) if t else 'ยังไม่ได้รับข้อมูล'}")
    emb.add_field(name="📦 stock ล่าสุด", value="\n".join(stock_lines), inline=False)
    footer = f"อัปเดตอัตโนมัติทุก {CHECK_INTERVAL} วิ"
    if manual_muted():
        footer += f"  •  🔕 ปิด ping อีก {dur(data['mute_until'] - time.time())}"
    elif in_quiet():
        footer += "  •  🌙 ช่วงห้ามรบกวน"
    emb.set_footer(text=footer)
    return emb



# ---------------------------------------------------------------------
# Ticket System & Verification Persistent Views
# ---------------------------------------------------------------------

# Regex pattern for auto-detecting video links pasted in chat
VIDEO_LINK_RE = re.compile(
    r"https?://(?:www\.)?(?:tiktok\.com/|vm\.tiktok\.com/|instagram\.com/reel/|youtube\.com/shorts/|youtu\.be/|twitter\.com/\w+/status/|x\.com/\w+/status/)[^\s]+",
    re.I
)


class DownloadButtonView(discord.ui.View):
    def __init__(self, download_url: str):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="กดดาวน์โหลด / เปิดคลิป", emoji="📥", url=download_url, style=discord.ButtonStyle.link))

class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="ปิดทิคเก็ต", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="ticket:close_btn")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("🔒 กำลังบันทึกประวัติและจะลบห้องทิคเก็ตนี้ภายใน 5 วินาที...", ephemeral=False)
        await asyncio.sleep(5)
        try:
            await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")
        except discord.HTTPException:
            pass


class TicketLaunchView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="เปิดทิคเก็ตสอบถามแอดมิน", emoji="📩", style=discord.ButtonStyle.primary, custom_id="ticket:open_btn")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        cat = discord.utils.get(guild.categories, name="🎫 ศูนย์ช่วยเหลือ (Support)")
        if not cat:
            cat = await guild.create_category("🎫 ห้องทิคเก็ต (Tickets)")

        channel_name = f"ticket-{interaction.user.id}"
        channel_name = re.sub(r"[^a-z0-9_-]", "", channel_name)[:20] or f"ticket-{interaction.user.id}"
        existing = discord.utils.get(cat.text_channels, name=channel_name)
        if existing:
            await interaction.response.send_message(f"⚠️ คุณมีห้องทิคเก็ตเปิดอยู่แล้วที่ {existing.mention}", ephemeral=True)
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True, embed_links=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)
        }

        try:
            ticket_ch = await guild.create_text_channel(channel_name, category=cat, overwrites=overwrites,
                                                         topic=f"Ticket ของ {interaction.user} (ID: {interaction.user.id})")
        except discord.Forbidden:
            await interaction.response.send_message("❌ บอทไม่มีสิทธิ์สร้างห้องทิคเก็ต กรุณาให้สิทธิ์ Manage Channels แก่บอท", ephemeral=True)
            return

        emb = discord.Embed(
            title="📩 ศูนย์ช่วยเหลือผู้ดูแลระบบ (Support Ticket)",
            description=(
                f"สวัสดีครับ {interaction.user.mention} ยินดีต้อนรับสู่ห้องช่วยเหลือ!\n\n"
                "> 📌 โปรดพิมพ์คำถาม รายละเอียดปัญหา หรือเรื่องที่ต้องการแจ้งไว้ในห้องนี้ได้เลยครับ\n"
                "> 👮 ทีมงานและผู้ดูแลจะเข้ามาตอบกลับโดยเร็วที่สุด\n"
            ),
            color=0x5865F2,
            timestamp=discord.utils.utcnow()
        )
        emb.add_field(name="👤 ผู้เปิดทิคเก็ต", value=interaction.user.mention, inline=True)
        emb.add_field(name="⏰ เวลาที่สร้าง", value=f"<t:{int(time.time())}:R>", inline=True)
        emb.set_footer(text="กดปุ่ม 'ปิดทิคเก็ต' ด้านล่างเมื่อเสร็จสิ้นการสนทนา")

        await ticket_ch.send(content=f"{interaction.user.mention}", embed=emb, view=TicketCloseView())
        await interaction.response.send_message(f"✅ สร้างห้องทิคเก็ตเรียบร้อยแล้วที่ {ticket_ch.mention}", ephemeral=True)


class VerifyView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="ยืนยันตัวตนเพื่อรับยศสมาชิก", emoji="✅", style=discord.ButtonStyle.success, custom_id="verify:member_btn")
    async def verify(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = discord.utils.get(interaction.guild.roles, name="🌟 สมาชิก | Member")
        if not role:
            try:
                role = await interaction.guild.create_role(name="🌟 สมาชิก | Member", colour=discord.Colour.green())
            except discord.Forbidden:
                await interaction.response.send_message("❌ บอทไม่มีสิทธิ์สร้างหรือมอบยศ ให้สิทธิ์ Manage Roles แล้วลองใหม่", ephemeral=True)
                return

        try:
            if role in interaction.user.roles:
                await interaction.response.send_message(f"คุณมียศ **{role.name}** อยู่แล้วครับ!", ephemeral=True)
            else:
                await interaction.user.add_roles(role)
                await interaction.response.send_message(f"🎉 ยืนยันตัวตนสำเร็จ! คุณได้รับยศ **{role.name}** และเข้าถึงห้องทั้งหมดแล้ว", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ บอทไม่สามารถให้ยศได้ โปรดย้ายยศบอทให้อยู่สูงกว่ายศสมาชิกใน Server Settings > Roles", ephemeral=True)

class DashView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="รีเฟรช", emoji="🔄", style=discord.ButtonStyle.primary, custom_id="rt:refresh")
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        global last_refresh
        await interaction.response.defer()
        if time.time() - last_refresh < 10:
            return
        last_refresh = time.time()
        await poll_once()

    @discord.ui.button(label="ปิด ping 1 ชม.", emoji="🔕", style=discord.ButtonStyle.secondary, custom_id="rt:mute")
    async def mute(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("ปุ่มนี้สำหรับแอดมินเท่านั้น", ephemeral=True)
            return
        if manual_muted():
            data["mute_until"] = 0
            msg = "🔔 เปิดการ ping แล้ว"
        else:
            data["mute_until"] = time.time() + 3600
            msg = "🔕 ปิดการ ping 1 ชั่วโมง (ยังโพสต์แจ้งเตือนอยู่ แค่ไม่ ping)"
        save()
        await interaction.response.send_message(msg, ephemeral=True)

    @discord.ui.button(label="รับ/เลิกรับแจ้งเตือนไข่", emoji="🔔", style=discord.ButtonStyle.success, custom_id="rt:role")
    async def role(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = interaction.guild.get_role(data["role_id"]) if interaction.guild else None
        if not role:
            await interaction.response.send_message("ยังไม่ได้ตั้งค่า ให้แอดมินรัน /setup ก่อน", ephemeral=True)
            return
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role)
                msg = f"เลิกรับแจ้งเตือนแล้ว (เอายศ {role.name} ออก)"
            else:
                await interaction.user.add_roles(role)
                msg = f"รับแจ้งเตือนแล้ว (ได้ยศ {role.name})"
        except discord.Forbidden:
            msg = "บอทให้ยศไม่ได้ ลองย้ายยศบอทให้อยู่สูงกว่ายศนี้"
        await interaction.response.send_message(msg, ephemeral=True)


async def update_dashboard():
    ch = bot.get_channel(data["channels"].get("status", 0))
    if not ch:
        return
    emb = dashboard_embed()
    if data["dashboard_msg"]:
        try:
            await ch.get_partial_message(data["dashboard_msg"]).edit(embed=emb, view=DashView())
            return
        except discord.NotFound:
            pass
        except discord.HTTPException:
            return
    try:
        msg = await ch.send(embed=emb, view=DashView())
        data["dashboard_msg"] = msg.id
        save()
    except discord.HTTPException:
        pass


async def send_alert(title: str, desc: str, color: int, ping: bool = False, mentions=()):
    ch = bot.get_channel(data["channels"].get("alerts", 0))
    if not ch:
        return
    parts = []
    if not is_muted():
        if ping and data["role_id"]:
            parts.append(f"<@&{data['role_id']}>")
        parts += [f"<@{u}>" for u in mentions]
    content = " ".join(parts) or None
    emb = discord.Embed(title=title[:250], description=desc[:3500], color=color, timestamp=discord.utils.utcnow())
    try:
        await ch.send(content=content, embed=emb,
                      allowed_mentions=discord.AllowedMentions(roles=True, users=True, everyone=False))
    except discord.HTTPException:
        pass


# ---------------------------------------------------------------------
# polling (status, stats, reminders)
# ---------------------------------------------------------------------
def begin_problem(r: dict, now: float):
    if not r["problem_since"]:
        r["problem_since"] = now
        r["last_remind"] = now
        r["reminded"] = 0


async def poll_once():
    async with poll_lock:
        accts = data["accounts"]
        now = time.time()
        if accts:
            res = await fetch_presences([a["user_id"] for a in accts.values()])
            for name, a in accts.items():
                r = get_rt(name)
                if res is not None and a["user_id"] in res:
                    ptype, loc = res[a["user_id"]]
                    prev = r["ptype"]
                    if prev == 2 and ptype == 2 and r["last_poll"]:
                        add = min(now - r["last_poll"], CHECK_INTERVAL * 2)
                        acct_day(name)["in_game"] += add
                        life_stats(name)["in_game"] += add
                    r["last_poll"] = now
                    r["ptype"], r["loc"] = ptype, loc
                    if ptype == 2 and prev != 2:
                        r["since"] = now
                    if prev is not None and prev != ptype:
                        if prev == 2:
                            sess = now - r["since"]
                            acct_day(name)["drops"] += 1
                            L = life_stats(name)
                            L["drops"] += 1
                            L["longest"] = max(L["longest"], sess)
                            begin_problem(r, now)
                            await send_alert(f"⚠️ {name} หลุดจากเกม",
                                             f"สถานะตอนนี้: **{acct_state(name)[1]}**\n"
                                             f"อยู่ในเกมมาก่อนหน้านี้ {dur(sess)}", RED, ping=True)
                        elif ptype == 2:
                            await send_alert(f"✅ {name} กลับเข้าเกมแล้ว", loc or "—", GREEN)
                if r["hb"]:
                    stale = now - r["hb"] > HEARTBEAT_TIMEOUT
                    if stale and not r["hb_stale"]:
                        acct_day(name)["freezes"] += 1
                        life_stats(name)["freezes"] += 1
                        begin_problem(r, now)
                        await send_alert(f"🧊 {name} heartbeat เงียบ",
                                         f"ไม่ได้รับสัญญาณเกิน {HEARTBEAT_TIMEOUT // 60} นาที\n"
                                         "เกมอาจค้าง หรือเครื่อง/สคริปต์หลุด", YELLOW, ping=True)
                    elif not stale and r["hb_stale"]:
                        await send_alert(f"💚 {name} heartbeat กลับมาแล้ว", "สัญญาณปกติ", GREEN)
                    r["hb_stale"] = stale
                if r["ptype"] == 2 and not r["hb_stale"]:
                    r["problem_since"] = 0
                if (r["problem_since"] and now - r["last_remind"] >= REMIND_EVERY_MIN * 60
                        and r["reminded"] < REMIND_MAX):
                    r["reminded"] += 1
                    r["last_remind"] = now
                    await send_alert(f"⏰ {name} ยังไม่กลับมาปกติ",
                                     f"ผ่านมา {dur(now - r['problem_since'])} • เตือนครั้งที่ {r['reminded']}/{REMIND_MAX}",
                                     ORANGE, ping=True)
        await update_dashboard()


# ---------------------------------------------------------------------
# daily tasks: summary, backup, scheduled announcements
# ---------------------------------------------------------------------
async def post_summary(day: str):
    d = data["days"].get(day)
    ch = bot.get_channel(data["channels"].get("alerts", 0))
    if not d or not ch:
        return
    emb = discord.Embed(title=f"📰 สรุปประจำวัน {day}", color=BLUE, timestamp=discord.utils.utcnow())
    for name in list(data["accounts"])[:20]:
        s = d["acct"].get(name)
        if not s:
            continue
        pct = s["in_game"] / 86400 * 100
        emb.add_field(name=name, value=(f"🟢 อยู่ในเกม {dur(s['in_game'])} ({pct:.0f}%)\n"
                                        f"⚠️ หลุด {s['drops']} ครั้ง • 🧊 ค้าง {s['freezes']} ครั้ง"), inline=True)
    if d["hits"]:
        top = sorted(d["hits"].items(), key=lambda x: -x[1])[:8]
        lines = []
        for key, n in top:
            feed, _, kw = key.partition(":")
            lines.append(f"• {FEEDS.get(feed, {}).get('label', feed)} — {kw} ×{n}")
        emb.add_field(name="👀 ที่ติดตามและเจอ", value="\n".join(lines), inline=False)
    emb.add_field(name="📦 stock ที่ได้รับ", value=f"{d['stocks']} ครั้ง", inline=False)
    try:
        await ch.send(embed=emb)
    except discord.HTTPException:
        pass


async def do_backup(force: bool = False) -> bool:
    ch = bot.get_channel(data["channels"].get("backup", 0))
    if not ch or (not data["accounts"] and not force):
        return False
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        await ch.send(f"💾 สำรองข้อมูล {now_local():%Y-%m-%d %H:%M}",
                      file=discord.File(io.BytesIO(payload), filename="tracker_data.json"))
        return True
    except discord.HTTPException:
        return False


async def auto_restore() -> bool:
    """Fresh disk (e.g. Render restart): load the latest backup posted by this bot."""
    if data["accounts"]:
        return False
    ch = bot.get_channel(data["channels"].get("backup", 0))
    if not ch:
        return False
    try:
        async for m in ch.history(limit=30):
            if m.author.id != bot.user.id:
                continue
            for att in m.attachments:
                if att.filename == "tracker_data.json":
                    if apply_backup(json.loads(await att.read())):
                        save()
                        print("restored data from backup message", m.id)
                        return True
    except Exception as e:
        print("auto_restore failed:", e)
    return False


async def post_announce(a: dict) -> bool:
    ch = bot.get_channel(data["channels"].get("news", 0))
    if not ch:
        return False
    label, color = ANNOUNCE_KINDS.get(a.get("kind"), ANNOUNCE_KINDS["announce"])
    emb = discord.Embed(title=f"{label} | {a['title']}"[:250], description=a["body"], color=color,
                        timestamp=discord.utils.utcnow())
    if str(a.get("image", "")).startswith(("http://", "https://")):
        emb.set_image(url=a["image"])
    emb.set_footer(text=f"โดย {a.get('by', '-')}")
    content = {"everyone": "@everyone", "here": "@here"}.get(a.get("ping"))
    try:
        await ch.send(content=content, embed=emb, allowed_mentions=discord.AllowedMentions(everyone=True))
        return True
    except discord.HTTPException:
        return False


async def fire_scheduled():
    now = time.time()
    due = [s for s in data["scheduled"] if s["at"] <= now]
    if not due:
        return
    data["scheduled"] = [s for s in data["scheduled"] if s["at"] > now]
    for s in due:
        await post_announce(s)
    save()


async def daily_tasks():
    lt = now_local()
    today = day_key(lt)
    if lt.hour >= SUMMARY_HOUR and data["last_summary_day"] != today:
        data["last_summary_day"] = today
        await post_summary(day_key(lt - timedelta(days=1)))
        save()
    if data["last_backup_day"] != today and await do_backup():
        data["last_backup_day"] = today
        save()
    prune_days()
    await fire_scheduled()


async def monitor_loop():
    await bot.wait_until_ready()
    await boot_done.wait()
    while not bot.is_closed():
        try:
            await poll_once()
            await daily_tasks()
        except Exception as e:
            print("poll error:", e)
        await asyncio.sleep(CHECK_INTERVAL)


# ---------------------------------------------------------------------
# web server (keep-alive + heartbeat)
# ---------------------------------------------------------------------
async def start_web():
    async def index(_):
        return web.Response(text="ok")

    async def heartbeat(request: web.Request):
        try:
            j = await request.json()
        except Exception:
            return web.Response(status=400, text="bad json")
        if j.get("secret") != HEARTBEAT_SECRET:
            return web.Response(status=403, text="forbidden")
        accts = data["accounts"]
        want = str(j.get("account", "")).lower()
        name = next((n for n in accts if n.lower() == want), None)
        if name is None and not want and len(accts) == 1:
            name = next(iter(accts))
        if name is None:
            return web.Response(status=404, text="unknown account")
        r = get_rt(name)
        r["hb"] = time.time()
        r["hb_info"] = str(j.get("info", ""))[:200]
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_post("/heartbeat", heartbeat)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", PORT).start()
    except OSError as e:
        print("web server failed:", e)


# ---------------------------------------------------------------------
# stock reader (eggs + fruits)
# ---------------------------------------------------------------------
async def notify_hits(feed: str, kws: list, text: str, items):
    meta = FEEDS[feed]
    low = text.lower()
    mention_ids, dm_ids = set(), set()
    for uid, subs in data["subs"].items():
        for s in subs:
            if s["feed"] == feed and kw_match(feed, s["kw"], low, items):
                (dm_ids if s["mode"] == "dm" else mention_ids).add(int(uid))
    desc = fmt_stock(feed, text, items, kws)
    title = f"{meta['label']} เจอที่ติดตาม: {', '.join(kws)}"
    await send_alert(title, desc, meta["color"], ping=True, mentions=mention_ids)
    if dm_ids:
        emb = discord.Embed(title=title[:250], description=desc[:3500], color=meta["color"],
                            timestamp=discord.utils.utcnow())
        for uid in dm_ids:
            try:
                user = bot.get_user(uid) or await bot.fetch_user(uid)
                await user.send(embed=emb)
            except (discord.Forbidden, discord.HTTPException):
                pass


async def handle_stock(feed: str, text: str):
    now = time.time()
    items = extract_items(feed, text)
    fd = data["feeds"][feed]
    fd["text"], fd["time"] = text[:3500], now
    hits = find_hits(feed, text, items)
    for kw in hits:
        fd["seen"][kw] = now
    ds = day_stats()
    ds["stocks"] += 1
    for kw in hits:
        k = f"{feed}:{kw}"
        ds["hits"][k] = ds["hits"].get(k, 0) + 1
    data["history"].append({"t": now, "feed": feed, "items": [n for n, _ in items][:40], "hits": hits})
    del data["history"][:-500]
    save()
    fresh = [kw for kw in hits if now - alert_cd.get((feed, kw), 0) > 300]
    for kw in fresh:
        alert_cd[(feed, kw)] = now
    if fresh:
        await notify_hits(feed, fresh, text, items)



# ---------------------------------------------------------------------
# Anti-Nuke & Anti-Raid Event Listeners
# ---------------------------------------------------------------------
@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    now = time.time()
    recent_channel_deletions.append((channel.guild.id, now))
    while recent_channel_deletions and now - recent_channel_deletions[0][1] > 15:
        recent_channel_deletions.popleft()
    count = sum(1 for gid, _ in recent_channel_deletions if gid == channel.guild.id)
    if count >= 3:
        msg = (f"🚨 **[ANTI-NUKE ALERT]** มีการลบห้องในเซิร์ฟเวอร์ `{channel.guild.name}` "
               f"ไปแล้ว **{count}** ห้องภายใน 15 วินาที! โปรดตรวจสอบ Audit Log ทันที")
        await send_alert("🚨 ตรวจพบการลบห้องผิดปกติ (Anti-Nuke)", msg, RED, ping=True)
        if channel.guild.owner:
            try:
                await channel.guild.owner.send(msg)
            except discord.HTTPException:
                pass


@bot.event
async def on_member_ban(guild: discord.Guild, user: discord.User):
    now = time.time()
    recent_member_bans.append((guild.id, now))
    while recent_member_bans and now - recent_member_bans[0][1] > 15:
        recent_member_bans.popleft()
    count = sum(1 for gid, _ in recent_member_bans if gid == guild.id)
    if count >= 3:
        msg = (f"🚨 **[ANTI-RAID ALERT]** มีการแบนสมาชิกในเซิร์ฟเวอร์ `{guild.name}` "
               f"ไปแล้ว **{count}** คนภายใน 15 วินาที! โปรดตรวจสอบว่าบอทหรือแอดมินถูกแฮกหรือไม่")
        await send_alert("🚨 ตรวจพบการแบนสมาชิกต่อเนื่อง (Anti-Raid)", msg, RED, ping=True)
        if guild.owner:
            try:
                await guild.owner.send(msg)
            except discord.HTTPException:
                pass

@bot.event
async def on_message(msg: discord.Message):
    if msg.author.id == bot.user.id:
        return

    # Check if a video link was pasted in chat
    if HAS_YTDL and msg.content and not feed_of_channel(msg.channel.id):
        m = VIDEO_LINK_RE.search(msg.content)
        if m:
            video_url = m.group(0)
            ydl_opts = {'format': 'best[ext=mp4]/best', 'quiet': True, 'no_warnings': True}
            loop = asyncio.get_running_loop()
            try:
                def extract():
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        return ydl.extract_info(video_url, download=False)
                info = await loop.run_in_executor(None, extract)
                if info:
                    dl_url = info.get("url") or info.get("webpage_url") or video_url
                    title = info.get("title", "คลิปวิดีโอ")
                    emb = discord.Embed(
                        title=f"🎬 {title[:150]}",
                        description="กดที่ปุ่มด้านล่างเพื่อดาวน์โหลดหรือเปิดคลิปได้ทันทีครับ",
                        color=0x57F287,
                        url=dl_url
                    )
                    if info.get("thumbnail"):
                        emb.set_thumbnail(url=info["thumbnail"])
                    await msg.reply(embed=emb, view=DownloadButtonView(dl_url), mention_author=False)
            except Exception:
                pass
    feed = feed_of_channel(msg.channel.id)
    if not feed:
        return
    text = message_text(msg)
    if text:
        await handle_stock(feed, text)


def stock_command_embed(feed: str) -> discord.Embed:
    meta, fd = FEEDS[feed], data["feeds"][feed]
    emb = discord.Embed(title=f"{meta['label']} — stock ล่าสุด", color=meta["color"],
                        timestamp=discord.utils.utcnow())
    emb.description = fmt_stock(feed, fd["text"], extract_items(feed, fd["text"]))
    emb.set_footer(text=f"ข้อมูลเมื่อ {ago(fd['time'])}")
    watch = data[meta["watch"]]
    if watch:
        emb.add_field(name="👀 ที่ติดตาม (เห็นล่าสุด)",
                      value="\n".join(f"• {k}: {ago(fd['seen'].get(k, 0))}" for k in watch)[:1000], inline=False)
    if feed == "fruit":
        # Find rarest fruit in stock and display its image as thumbnail
        rarest_fruit = None
        for r_name in RARITY_ORDER:
            for n, _ in items:
                if FRUITS_DATA.get(n, {}).get("rarity") == r_name:
                    rarest_fruit = n
                    break
            if rarest_fruit:
                break
        if rarest_fruit and FRUITS_DATA.get(rarest_fruit, {}).get("image"):
            emb.set_thumbnail(url=FRUITS_DATA[rarest_fruit]["image"])
            emb.add_field(name="⭐ ผลเด่นใน Stock", value=f"**{rarest_fruit}** ({FRUITS_DATA[rarest_fruit]['rarity']})", inline=True)

        nxt = get_next_dealer_restock_ts()
        emb.add_field(name="⏳ restock รอบถัดไป (นับถอยหลัง)",
                      value=f"<t:{nxt}:R> (<t:{nxt}:t>)",
                      inline=False)
    return emb


# ---------------------------------------------------------------------
# slash commands
# ---------------------------------------------------------------------
async def account_ac(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=n, value=n) for n in data["accounts"] if current.lower() in n.lower()][:25]


@bot.tree.command(name="setup", description="สร้างห้อง ยศ และแดชบอร์ดให้อัตโนมัติ (รันซ้ำได้ ไม่สร้างซ้ำ)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def setup(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    g = interaction.guild
    made, reused = [], []
    try:
        role = g.get_role(data["role_id"]) or discord.utils.get(g.roles, name=ROLE_NAME)
        if role:
            reused.append(f"ยศ {role.name}")
        else:
            role = await g.create_role(name=ROLE_NAME, mentionable=True, colour=discord.Colour.gold())
            made.append(f"ยศ {role.name}")
        data["role_id"] = role.id

        # Roles creation
        member_role = discord.utils.get(g.roles, name="🌟 สมาชิก | Member")
        if not member_role:
            member_role = await g.create_role(name="🌟 สมาชิก | Member", colour=discord.Colour.green())
            made.append(f"ยศ {member_role.name}")

        # 1. Info & Welcome Category
        cat_info = discord.utils.get(g.categories, name="📌 ข้อมูล & เริ่มต้น (Info)")
        if not cat_info:
            cat_info = await g.create_category("📌 ข้อมูล & เริ่มต้น (Info)", position=0)
            made.append("หมวด 📌 ข้อมูล & เริ่มต้น")

        ch_welcome = discord.utils.get(g.text_channels, name="ยินดีต้อนรับ-welcome")
        if not ch_welcome:
            ch_welcome = await g.create_text_channel("ยินดีต้อนรับ-welcome", category=cat_info, topic="ยินดีต้อนรับสมาชิกใหม่เข้าสู่เซิร์ฟเวอร์")
            made.append("#ยินดีต้อนรับ-welcome")
            emb_wel = discord.Embed(
                title="👋 ยินดีต้อนรับเข้าสู่เซิร์ฟเวอร์!",
                description=(
                    "ยินดีต้อนรับสมาชิกทุกคนเข้าสู่ชุมชนของเราครับ!\n\n"
                    "**📌 ขั้นตอนเริ่มต้น:**\n"
                    "> 1. ไปที่ห้องยืนยันตัวตนเพื่อกดรับยศสมาชิก\n"
                    "> 2. ติดตาม Stock ไข่และผลปีศาจได้ที่หมวดหมู่อัตโนมัติ\n"
                    "> 3. หากมีข้อสงสัยหรือต้องการความช่วยเหลือ สามารถเปิดทิคเก็ตถามแอดมินได้ตลอดเวลาครับ"
                ),
                color=0x5865F2
            )
            await ch_welcome.send(embed=emb_wel)

        ch_verify = discord.utils.get(g.text_channels, name="ยืนยันตัวตน-verify")
        if not ch_verify:
            ch_verify = await g.create_text_channel("ยืนยันตัวตน-verify", category=cat_info, topic="กดยืนยันตัวตนเพื่อปลดล็อคห้องทั้งหมด")
            made.append("#ยืนยันตัวตน-verify")
            emb_ver = discord.Embed(
                title="🛡️ ยืนยันตัวตนเพื่อเข้าสู่เซิร์ฟเวอร์",
                description=(
                    "โปรดกดปุ่มสีเขียว **'ยืนยันตัวตนเพื่อรับยศสมาชิก'** ด้านล่างนี้\n"
                    "เพื่อรับยศ `🌟 สมาชิก | Member` และปลดล็อคการเข้าถึงห้องพูดคุยและห้องติดตามทั้งหมดครับ"
                ),
                color=0x57F287
            )
            await ch_verify.send(embed=emb_ver, view=VerifyView())

        # 2. Support / Ticket Category
        cat_support = discord.utils.get(g.categories, name="🎫 ศูนย์ช่วยเหลือ (Support)")
        if not cat_support:
            cat_support = await g.create_category("🎫 ศูนย์ช่วยเหลือ (Support)", position=2)
            made.append("หมวด 🎫 ศูนย์ช่วยเหลือ")

        ch_ticket = discord.utils.get(g.text_channels, name="เปิดทิคเก็ต-ticket")
        if not ch_ticket:
            ch_ticket = await g.create_text_channel("เปิดทิคเก็ต-ticket", category=cat_support, topic="กดปุ่มเพื่อเปิดห้องสนทนาส่วนตัวกับแอดมิน")
            made.append("#เปิดทิคเก็ต-ticket")
            emb_tick = discord.Embed(
                title="📩 ศูนย์ช่วยเหลือและติดต่อแอดมิน (Support Panel)",
                description=(
                    "หากคุณพบปัญหา มีข้อสงสัย ต้องการแจ้งเรื่อง หรือติดต่อสอบถามทีมงาน\n"
                    "> กดปุ่ม **'เปิดทิคเก็ตสอบถามแอดมิน'** ด้านล่างเพื่อสร้างห้องสนทนาส่วนตัวได้ทันทีครับ"
                ),
                color=0x5865F2
            )
            emb_tick.set_footer(text="ระบบทิคเก็ตจะสร้างห้องเฉพาะคุณและแอดมินเท่านั้น")
            await ch_ticket.send(embed=emb_tick, view=TicketLaunchView())

        # 3. Tracker Category
        cat_tracker = discord.utils.get(g.categories, name=CAT_NAME)
        if not cat_tracker:
            cat_tracker = await g.create_category(CAT_NAME, position=1)
            made.append(f"หมวด {CAT_NAME}")

        topics = {
            "status": ("แดชบอร์ดสถานะบัญชี อัปเดตอัตโนมัติ", False),
            "stock": ("ห้องรับ stock ไข่ — กด Follow ห้องประกาศมาที่นี่ หรือใช้ /egg update_stock", False),
            "fruit": ("ห้องรับ stock ผลปีศาจ Blox Fruits — กด Follow ห้องประกาศมาที่นี่ หรือใช้ /fruit update_stock", False),
            "alerts": ("แจ้งเตือนหลุดเกม/ค้าง/เจอที่ติดตาม และสรุปรายวัน", False),
            "news": ("ประกาศ/อัปเดต (ใช้คำสั่ง /announce new)", False),
            "backup": ("สำรองข้อมูลบอทอัตโนมัติ (ห้องส่วนตัว เห็นเฉพาะแอดมิน)", True),
        }
        for key, (topic, private) in topics.items():
            cname = CHANNEL_NAMES[key]
            ch = g.get_channel(data["channels"].get(key, 0)) or discord.utils.get(g.text_channels, name=cname)
            if ch:
                reused.append(f"#{ch.name}")
            else:
                kwargs = {}
                if private:
                    kwargs["overwrites"] = {
                        g.default_role: discord.PermissionOverwrite(view_channel=False),
                        g.me: discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                          attach_files=True, read_message_history=True),
                    }
                ch = await g.create_text_channel(cname, category=cat_tracker, topic=topic, **kwargs)
                made.append(f"#{ch.name}")
            data["channels"][key] = ch.id
        await update_dashboard()
    except discord.Forbidden:
        await interaction.followup.send("❌ บอทไม่มีสิทธิ์พอ โปรดให้สิทธิ์ **Manage Channels** และ **Manage Roles** แล้วรันใหม่", ephemeral=True)
        return

    save()
    await update_dashboard()
    emb = discord.Embed(title="🌟 เซ็ตอัพระบบเซิร์ฟเวอร์เสร็จสมบูรณ์!", color=0x57F287, timestamp=discord.utils.utcnow())
    emb.description = "บอทได้สร้างห้อง หมวดหมู่ ยศ แดชบอร์ด และระบบช่วยเหลือให้พร้อมใช้งานเรียบร้อยแล้วครับ"
    emb.add_field(name="📦 สร้างใหม่", value="\n".join(f"• {x}" for x in made) or "—", inline=True)
    emb.add_field(name="🔄 มีอยู่แล้ว (ใช้ต่อ)", value="\n".join(f"• {x}" for x in reused) or "—", inline=True)
    emb.add_field(name="🚀 ฟังก์ชันที่พร้อมใช้งานทันที", value=(
        "1. **ระบบทิคเก็ต**: สมาชิกกดปุ่มเปิดห้องคุยส่วนตัวกับแอดมินได้ที่ห้องทิคเก็ต\n"
        "2. **ระบบยืนยันตัวตน**: สมาชิกกดปุ่มรับยศเข้าห้องได้ที่ห้องยืนยันตัวตน\n"
        "3. **เช็กไอดี Roblox สด**: ใช้ `/check <roblox>` ดูได้ทันทีว่าใครออน/เล่นแมพไหน\n"
        "4. **สารานุกรมผลปีศาจ**: ใช้ `/fruit info` ดูรูปภาพจริงและราคา\n"
        "5. **คุยกับ Gemini AI**: ใช้ `/ask <prompt>` ถามได้ทุกเรื่อง\n"
        "6. **เปิดเพลง & ลบข้อความ**: ใช้ `/play` และ `/clear`"
    ), inline=False)
    await interaction.followup.send(embed=emb, ephemeral=True)
account_group = app_commands.Group(name="account", description="จัดการบัญชี Roblox ที่ติดตาม",
                                   default_permissions=discord.Permissions(manage_guild=True), guild_only=True)


@account_group.command(name="add", description="เพิ่มบัญชี (ใส่ชื่อผู้ใช้ Roblox หรือ userId ก็ได้)")
@app_commands.describe(name="ชื่อเรียกที่ตั้งเอง เช่น main, alt1", roblox="ชื่อผู้ใช้หรือ userId ของ Roblox")
async def account_add(interaction: discord.Interaction, name: str, roblox: str):
    await interaction.response.defer(ephemeral=True)
    name = name.strip()[:24]
    if not name or name.lower() in (n.lower() for n in data["accounts"]):
        await interaction.followup.send("ชื่อนี้ถูกใช้แล้วหรือว่างเปล่า", ephemeral=True)
        return
    found = await resolve_user(roblox)
    if not found:
        await interaction.followup.send("❌ หาบัญชีนี้ใน Roblox ไม่เจอ ตรวจชื่อ/ID อีกครั้ง", ephemeral=True)
        return
    uid, uname = found
    data["accounts"][name] = {"user_id": uid, "username": uname}
    save()
    await poll_once()
    emb = discord.Embed(title="➕ เพิ่มบัญชีแล้ว", description=f"**{name}** = @{uname} (`{uid}`)", color=GREEN)
    img = await avatar_url(uid)
    if img:
        emb.set_thumbnail(url=img)
    await interaction.followup.send(embed=emb, ephemeral=True)


@account_group.command(name="remove", description="เอาบัญชีออก")
@app_commands.autocomplete(name=account_ac)
async def account_remove(interaction: discord.Interaction, name: str):
    key = next((n for n in data["accounts"] if n.lower() == name.lower()), None)
    if not key:
        await interaction.response.send_message("ไม่พบบัญชีนี้", ephemeral=True)
        return
    del data["accounts"][key]
    rt.pop(key, None)
    save()
    await interaction.response.send_message(f"🗑️ เอา **{key}** ออกแล้ว", ephemeral=True)
    await update_dashboard()


@account_group.command(name="list", description="ดูรายชื่อบัญชีที่ติดตาม")
async def account_list(interaction: discord.Interaction):
    if not data["accounts"]:
        await interaction.response.send_message("ยังไม่มีบัญชี ใช้ `/account add`", ephemeral=True)
        return
    lines = [f"• **{n}** — @{a['username']} (`{a['user_id']}`)" for n, a in data["accounts"].items()]
    await interaction.response.send_message(embed=discord.Embed(title="👥 บัญชีที่ติดตาม", description="\n".join(lines), color=BLUE),
                                            ephemeral=True)


bot.tree.add_command(account_group)


# ---- watch list (admin; eggs or fruits) ----
watch_group = app_commands.Group(name="watch", description="จัดการคำ/ชื่อที่ติดตาม (ไข่ หรือ ผลปีศาจ)",
                                 default_permissions=discord.Permissions(manage_guild=True), guild_only=True)


@watch_group.command(name="add", description="เพิ่มคำที่ติดตาม เช่น ชื่อไข่หรือผลปีศาจที่หายาก")
@app_commands.choices(feed=FEED_CHOICES)
async def watch_add(interaction: discord.Interaction, keyword: str, feed: str = "egg"):
    lst = data[FEEDS[feed]["watch"]]
    keyword = keyword.strip()[:40]
    if not keyword or keyword.lower() in (k.lower() for k in lst):
        await interaction.response.send_message("มีคำนี้อยู่แล้วหรือว่างเปล่า", ephemeral=True)
        return
    lst.append(keyword)
    save()
    await interaction.response.send_message(f"👀 ติดตาม **{keyword}** ({FEEDS[feed]['short']}) แล้ว", ephemeral=True)


@watch_group.command(name="remove", description="เลิกติดตามคำ")
@app_commands.choices(feed=FEED_CHOICES)
async def watch_remove(interaction: discord.Interaction, keyword: str, feed: str = "egg"):
    lst = data[FEEDS[feed]["watch"]]
    key = next((k for k in lst if k.lower() == keyword.strip().lower()), None)
    if not key:
        await interaction.response.send_message("ไม่พบคำนี้", ephemeral=True)
        return
    lst.remove(key)
    data["feeds"][feed]["seen"].pop(key, None)
    save()
    await interaction.response.send_message(f"เลิกติดตาม **{key}** แล้ว", ephemeral=True)


@watch_group.command(name="list", description="ดูคำที่ติดตามอยู่")
@app_commands.choices(feed=FEED_CHOICES)
async def watch_list(interaction: discord.Interaction, feed: Optional[str] = None):
    emb = discord.Embed(title="👀 คำที่ติดตาม", color=GOLD)
    for f in ([feed] if feed else list(FEEDS)):
        lines = [f"• {k} — เห็นล่าสุด {ago(data['feeds'][f]['seen'].get(k, 0))}" for k in data[FEEDS[f]["watch"]]]
        emb.add_field(name=FEEDS[f]["label"], value="\n".join(lines) or "ยังไม่มี ใช้ `/watch add`", inline=False)
    await interaction.response.send_message(embed=emb, ephemeral=True)


bot.tree.add_command(watch_group)


# ---- personal notifications (anyone) ----
notify_group = app_commands.Group(name="notify", description="ตั้งแจ้งเตือนส่วนตัวเมื่อมีของที่รอ", guild_only=True)
MODE_CHOICES = [app_commands.Choice(name="ส่ง DM หาฉัน", value="dm"),
                app_commands.Choice(name="แท็กฉันในห้องแจ้งเตือน", value="mention")]


@notify_group.command(name="add", description="ให้บอทเรียกเมื่อเจอไข่/ผลปีศาจที่ต้องการ")
@app_commands.describe(keyword="ชื่อที่รอ เช่น Kitsune", mode="เลือกวิธีแจ้งเตือน")
@app_commands.choices(feed=FEED_CHOICES, mode=MODE_CHOICES)
async def notify_add(interaction: discord.Interaction, feed: str, keyword: str, mode: str = "dm"):
    keyword = keyword.strip()[:40]
    if not keyword:
        await interaction.response.send_message("ใส่ชื่อที่ต้องการรอด้วย", ephemeral=True)
        return
    subs = data["subs"].setdefault(str(interaction.user.id), [])
    if len(subs) >= 15:
        await interaction.response.send_message("ตั้งได้สูงสุด 15 รายการ ลบบางอันก่อนด้วย `/notify remove`", ephemeral=True)
        return
    if any(s["feed"] == feed and s["kw"].lower() == keyword.lower() for s in subs):
        await interaction.response.send_message("คุณตั้งรายการนี้ไว้แล้ว", ephemeral=True)
        return
    subs.append({"feed": feed, "kw": keyword, "mode": mode})
    save()
    how = "ส่ง DM" if mode == "dm" else "แท็กในห้องแจ้งเตือน"
    note = "\nถ้าเลือก DM ต้องเปิดรับข้อความส่วนตัวจากสมาชิกเซิร์ฟเวอร์นี้ด้วย" if mode == "dm" else ""
    await interaction.response.send_message(
        f"🔔 จะ{how}เมื่อเจอ **{keyword}** ({FEEDS[feed]['short']}){note}", ephemeral=True)


@notify_group.command(name="remove", description="เลิกรอรายการนี้")
@app_commands.choices(feed=FEED_CHOICES)
async def notify_remove(interaction: discord.Interaction, feed: str, keyword: str):
    subs = data["subs"].get(str(interaction.user.id), [])
    hit = next((s for s in subs if s["feed"] == feed and s["kw"].lower() == keyword.strip().lower()), None)
    if not hit:
        await interaction.response.send_message("ไม่พบรายการนี้", ephemeral=True)
        return
    subs.remove(hit)
    if not subs:
        data["subs"].pop(str(interaction.user.id), None)
    save()
    await interaction.response.send_message(f"เลิกรอ **{hit['kw']}** แล้ว", ephemeral=True)


@notify_group.command(name="list", description="ดูรายการที่คุณรออยู่")
async def notify_list(interaction: discord.Interaction):
    subs = data["subs"].get(str(interaction.user.id), [])
    lines = [f"• {FEEDS[s['feed']]['label']} — **{s['kw']}** ({'DM' if s['mode'] == 'dm' else 'แท็ก'})" for s in subs]
    await interaction.response.send_message(
        embed=discord.Embed(title="🔔 รายการที่คุณรอ", description="\n".join(lines) or "ยังไม่มี ใช้ `/notify add`", color=BLUE),
        ephemeral=True)


bot.tree.add_command(notify_group)


# ---- status / stock / history / uptime ----
@bot.tree.command(name="status", description="ดูสถานะบัญชี (เว้นว่าง = ทุกบัญชี)")
@app_commands.autocomplete(account=account_ac)
async def status(interaction: discord.Interaction, account: Optional[str] = None):
    await interaction.response.defer()
    await poll_once()
    if not account:
        await interaction.followup.send(embed=dashboard_embed())
        return
    name = next((n for n in data["accounts"] if n.lower() == account.lower()), None)
    if not name:
        await interaction.followup.send("ไม่พบบัญชีนี้")
        return
    a, r = data["accounts"][name], get_rt(name)
    emoji, label = acct_state(name)
    emb = discord.Embed(title=f"{emoji} {name}", description=f"@{a['username']}",
                        color={"🟢": GREEN, "🟡": YELLOW, "🔴": RED, "🔵": BLUE}.get(emoji, GRAY),
                        url=f"https://www.roblox.com/users/{a['user_id']}/profile",
                        timestamp=discord.utils.utcnow())
    emb.add_field(name="สถานะ", value=label, inline=True)
    if r["ptype"] == 2:
        emb.add_field(name="อยู่ที่", value=r["loc"] or "ซ่อนอยู่", inline=True)
        emb.add_field(name="อยู่มา", value=dur(time.time() - r["since"]) if r["since"] else "—", inline=True)
    emb.add_field(name="Heartbeat", value=(f"{ago(r['hb'])}\n{r['hb_info']}" if r["hb"] else "ไม่ได้ใช้"), inline=False)
    img = await avatar_url(a["user_id"])
    if img:
        emb.set_thumbnail(url=img)
    await interaction.followup.send(embed=emb)



# ---------------------------------------------------------------------
# Server Security Audit & Vulnerability Scanner
# ---------------------------------------------------------------------
@bot.tree.command(name="audit", description="ตรวจหาจุดอ่อนและความปลอดภัยของเซิร์ฟเวอร์ (Security Audit)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.guild_only()
async def security_audit(interaction: discord.Interaction):
    await interaction.response.defer()
    g = interaction.guild
    score = 100
    critical_issues = []
    warnings = []
    good_points = []

    # 1. Check @everyone permissions
    ev = g.default_role
    if ev.permissions.administrator:
        score -= 50
        critical_issues.append("🚨 **ยศ @everyone มีสิทธิ์ Administrator!** (อันตรายสูงสุด ทุกคนที่เข้าเซิร์ฟเวอร์สามารถควบคุมเซิร์ฟเวอร์ได้ 100%)")
    if ev.permissions.manage_guild or ev.permissions.manage_roles or ev.permissions.manage_channels:
        score -= 25
        critical_issues.append("🚨 **ยศ @everyone มีสิทธิ์จัดการเซิร์ฟเวอร์/ห้อง/ยศ** (เสี่ยงต่อการโดนบอทสแปมลบห้อง)")
    if ev.permissions.ban_members or ev.permissions.kick_members:
        score -= 25
        critical_issues.append("🚨 **ยศ @everyone มีสิทธิ์แบนหรือเตะสมาชิก**")
    if ev.permissions.mention_everyone:
        score -= 15
        warnings.append("⚠️ **ยศ @everyone สามารถแท็ก @everyone / @here ได้** (เสี่ยงต่อการโดนสแปมแท็กรบกวนสมาชิก)")

    # 2. Check Verification Level
    if g.verification_level == discord.VerificationLevel.none:
        score -= 20
        critical_issues.append("🚨 **ระบบคัดกรองสมาชิก (Verification Level) ปิดอยู่ (None)** บอทสแปมและบัญชีปลอมเข้าถึงได้ทันทีโดยไม่ต้องยืนยันตัวตน")
    elif g.verification_level == discord.VerificationLevel.low:
        score -= 10
        warnings.append("⚠️ **ระดับการยืนยันตัวตนต่ำ (Low)** แนะนำปรับเป็น Medium หรือ High เพื่อป้องกันการสแปมไอดีเด็ก")
    else:
        good_points.append("✅ ระดับการคัดกรองสมาชิก (Verification Level) อยู่ในเกณฑ์ดี")

    # 3. Check 2FA requirement for moderators
    if g.mfa_level == discord.MFALevel.disabled:
        score -= 15
        warnings.append("⚠️ **ไม่ได้เปิดบังคับ 2FA สำหรับผู้ดูแล (2FA Requirement)** หากแอดมินโดนขโมยรหัสผ่าน เซิร์ฟเวอร์จะตกอยู่ในอันตราย")
    else:
        good_points.append("✅ เปิดระบบบังคับ 2FA สำหรับแอดมินแล้ว")

    # 4. Check Explicit Content Filter
    if g.explicit_content_filter == discord.ContentFilter.disabled:
        score -= 10
        warnings.append("⚠️ **ระบบสแกนรูปภาพลามกอนาจาร/ไวรัส (Explicit Content Filter) ปิดอยู่**")
    else:
        good_points.append("✅ ระบบคัดกรองเนื้อหาอัตโนมัติเปิดใช้งานอยู่")

    # 5. Check Dangerous Admin Roles
    admin_roles = [r for r in g.roles if r.permissions.administrator and not r.is_bot_managed()]
    if len(admin_roles) > 3:
        score -= 10
        warnings.append(f"⚠️ มีบทบาทที่ถือสิทธิ์ Administrator ถึง **{len(admin_roles)}** ยศ (ยิ่งมียศแอดมินเยอะ ความเสี่ยงถูกเจาะยิ่งสูง)")

    score = max(0, min(100, score))
    if score >= 85:
        color = GREEN
        status_label = "🟢 ความปลอดภัยสูง (Very Secure)"
    elif score >= 60:
        color = YELLOW
        status_label = "🟡 มีจุดเสี่ยงปานกลาง (Moderate Risk)"
    else:
        color = RED
        status_label = "🔴 มีช่องโหว่อันตรายสูง (High Risk)"

    emb = discord.Embed(title=f"🛡️ รายงานตรวจสอบความปลอดภัย: {g.name}", color=color, timestamp=discord.utils.utcnow())
    emb.description = f"### คะแนนความปลอดภัย: **{score}/100**\n**สถานะ:** {status_label}"

    if critical_issues:
        emb.add_field(name="🚨 ช่องโหว่ร้ายแรงที่ต้องแก้ทันที", value="\n".join(critical_issues), inline=False)
    if warnings:
        emb.add_field(name="⚠️ ข้อควรระวังและจุดที่ควรปรับปรุง", value="\n".join(warnings), inline=False)
    if good_points:
        emb.add_field(name="✅ จุดที่ตั้งค่าได้ปลอดภัยแล้ว", value="\n".join(good_points), inline=False)

    emb.add_field(
        name="🔧 คำแนะนำขั้นตอนแก้ไขเพื่อความปลอดภัยสูงสุด",
        value=(
            "1. เข้า **Server Settings > Roles > @everyone** แล้วปิด `Mention Everyone`, `Administrator` และสิทธิ์ `Manage` ทั้งหมด\n"
            "2. เข้า **Server Settings > Safety Setup** ปรับระดับเป็น **Medium** หรือ **High**\n"
            "3. เปิดใช้งาน **2FA Requirement for Moderation** เพื่อป้องกันแอดมินถูกแฮกบัญชี\n"
            "4. เปิด **AutoMod** และ **Explicit Content Filter** ให้สแกนข้อความและรูปภาพทั้งหมด"
        ),
        inline=False
    )
    emb.set_footer(text="ระบบวิเคราะห์จุดอ่อนเซิร์ฟเวอร์โดย Discord Tracker Bot v4")
    await interaction.followup.send(embed=emb)


# ---------------------------------------------------------------------
# Moderation: Clear Messages
# ---------------------------------------------------------------------

# ---------------------------------------------------------------------
# AI Assistant (Google Gemini 1.5 Flash)
# ---------------------------------------------------------------------
@bot.tree.command(name="ask", description="ถามคำถามหรือคุยกับ Google Gemini AI ฟรี")
@app_commands.describe(prompt="คำถามหรือข้อความที่ต้องการคุยกับ AI")
async def ask_ai(interaction: discord.Interaction, prompt: str):
    key = GEMINI_API_KEY or os.getenv("GEMINI_API_KEY")
    if not key:
        await interaction.response.send_message(
            "⚠️ ยังไม่ได้ตั้งค่า `GEMINI_API_KEY`\n"
            "• ไปรับ API Key ฟรีได้ที่ https://aistudio.google.com/ (ไม่ต้องผูกบัตรเครดิต)\n"
            "• นำมาตั้งค่าใน Environment Variable `GEMINI_API_KEY` บน Render หรือใส่ในโค้ดด้านบนครับ",
            ephemeral=True
        )
        return

    await interaction.response.defer()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 1200}
    }

    try:
        async with bot.session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status == 200:
                result = await resp.json()
                try:
                    reply = result["candidates"][0]["content"]["parts"][0]["text"].strip()
                except (KeyError, IndexError):
                    reply = "ขออภัยครับ AI ไม่สามารถตอบคำถามนี้ได้ในขณะนี้"
            elif resp.status == 400:
                reply = "❌ ข้อผิดพลาด: API Key ไม่ถูกต้อง หรือรูปแบบคำถามผิดพลาด"
            elif resp.status == 429:
                reply = "⏳ มีการใช้งานเกินโควตาชั่วคราว โปรดรอสักครู่แล้วลองใหม่"
            else:
                err_text = await resp.text()
                reply = f"❌ เกิดข้อผิดพลาดจากเซิร์ฟเวอร์ Gemini ({resp.status}): {err_text[:200]}"
    except asyncio.TimeoutError:
        reply = "⏱️ การเชื่อมต่อไปยัง Gemini ใช้เวลานานเกินไป โปรดลองใหม่อีกครั้ง"
    except Exception as e:
        reply = f"❌ เกิดข้อผิดพลาดในการเชื่อมต่อ: {e}"

    # Format reply for Discord
    emb = discord.Embed(title=f"💬 {prompt[:100]}", color=BLUE, timestamp=discord.utils.utcnow())
    if len(reply) <= 4000:
        emb.description = reply
        emb.set_footer(text="Google Gemini 1.5 Flash • AI Assistant")
        await interaction.followup.send(embed=emb)
    else:
        # If longer than embed limit
        emb.description = reply[:4000]
        emb.set_footer(text="Google Gemini 1.5 Flash (ตัดข้อความเนื่องจากยาวเกินกำหนด)")
        await interaction.followup.send(embed=emb)
        for i in range(4000, len(reply), 1900):
            await interaction.followup.send(reply[i:i+1900])


# ---------------------------------------------------------------------
# Translation & Video Downloader Systems
# ---------------------------------------------------------------------

# ---------------------------------------------------------------------
# Blox Fruits Trade Calculator (/trade) & Giveaway System (/giveaway)
# ---------------------------------------------------------------------
def resolve_fruit_list(raw_str: str):
    """Parse comma-separated fruit names into canonical fruit names."""
    found = []
    for part in raw_str.split(","):
        p = part.strip().lower()
        if not p:
            continue
        if p in FRUIT_ALIAS:
            found.append(FRUIT_ALIAS[p])
            continue
        match = next((k for k in FRUITS_DATA if k.lower() == p or p in k.lower()), None)
        if match:
            found.append(match)
    return found[:4]



# ---------------------------------------------------------------------
# 1. Live Web Redeem Codes Fetcher (/codes)
# ---------------------------------------------------------------------
FALLBACK_BLOX_CODES = {
    "exp": [
        ("KITT_RESET", "รีเซ็ตค่าสถานะฟรี (Stat Reset)"),
        ("Sub2CaptainMaui", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("SUB2GAMERROBOT_EXP1", "คูณ XP 2 เท่า นาน 30 นาที"),
        ("Enyu_is_Pro", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("Magicbus", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("JCWK", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("Starcodeheo", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("Bluxxy", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("Sub2Fer999", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("TheGreatAce", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("Sub2OfficialNoobie", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("Axiore", "คูณ XP 2 เท่า นาน 20 นาที"),
        ("Sub2Daigrock", "คูณ XP 2 เท่า นาน 15 นาที"),
        ("TantaiGaming", "คูณ XP 2 เท่า นาน 15 นาที"),
        ("StrawHatMaine", "คูณ XP 2 เท่า นาน 15 นาที"),
    ],
    "reset": [
        ("KITT_RESET", "รีสแตทฟรี 1 ครั้ง"),
        ("SUB2GAMERROBOT_RESET1", "รีสแตทฟรี 1 ครั้ง"),
        ("Sub2UncleKizaru", "รีสแตทฟรี 1 ครั้ง"),
    ],
    "beli": [
        ("fudd10_v2", "$2 Beli"),
        ("Fudd10", "$1 Beli"),
        ("Bignews", "ฉายาในเกม 'Big News'"),
    ]
}


async def fetch_live_bloxfruits_codes() -> List[tuple]:
    """Fetch active codes directly from the Blox Fruits Official Fandom Wiki via MediaWiki API."""
    api_url = "https://blox-fruits.fandom.com/api.php?action=parse&page=Codes&prop=wikitext&format=json"
    live_codes = []
    try:
        async with bot.session.get(api_url, timeout=aiohttp.ClientTimeout(total=12)) as resp:
            if resp.status == 200:
                data_json = await resp.json()
                wikitext = data_json.get("parse", {}).get("wikitext", {}).get("*", "")
                # Only parse the active codes section before Expired Codes
                active_section = wikitext.split("Expired")[0] if "Expired" in wikitext else wikitext
                # Match table rows like | CODE || Reward
                pattern = re.compile(r"\|\s*(?:'{3}|<code>)?([A-Za-z0-9_!]+)(?:'{3}|</code>)?\s*(?:\|\||\n\|)\s*([^\n|{}]+)")
                for m in pattern.finditer(active_section):
                    code_str = m.group(1).strip()
                    reward_str = re.sub(r"\[\[|\]\]|'{2,3}", "", m.group(2)).strip()
                    if len(code_str) >= 4 and code_str.lower() not in ("code", "codes", "status", "reward", "description"):
                        if not any(c == code_str for c, _ in live_codes):
                            live_codes.append((code_str, reward_str[:80]))
    except Exception as e:
        print("Live codes fetch error:", e)
    return live_codes[:25]


@bot.tree.command(name="codes", description="ดึงโค้ดฟรีล่าสุด (2x EXP / รีสแตท) สดจากเว็บไซต์ฐานข้อมูลเกม")
async def get_codes(interaction: discord.Interaction):
    await interaction.response.defer()
    live_list = await fetch_live_bloxfruits_codes()

    emb = discord.Embed(
        title="🎁 รวมโค้ดฟรี Blox Fruits ล่าสุด (Live Web Codes)",
        color=0x00D2D3,
        url="https://blox-fruits.fandom.com/wiki/Codes",
        timestamp=discord.utils.utcnow()
    )

    if live_list:
        emb.description = (
            "🌐 **สถานะ:** ดึงข้อมูลสดล่าสุดจากเว็บไซต์ฐานข้อมูล [Blox Fruits Wiki](https://blox-fruits.fandom.com/wiki/Codes) สำเร็จ!\n"
            "> ก๊อปปี้โค้ดด้านล่างไปกรอกที่ไอคอนรูปของขวัญ 🎁 มุมซ้ายล่างในเกมได้เลยครับ"
        )
        exp_lines = []
        reset_lines = []
        other_lines = []
        for code_str, rew in live_list:
            low_r = rew.lower()
            if "reset" in low_r or "stat" in low_r or "refund" in low_r:
                reset_lines.append(f"• `{code_str}` — {rew}")
            elif "exp" in low_r or "xp" in low_r or "experience" in low_r:
                exp_lines.append(f"• `{code_str}` — {rew}")
            else:
                other_lines.append(f"• `{code_str}` — {rew}")

        if exp_lines:
            emb.add_field(name="⚡ โค้ดคูณ XP 2 เท่า (2x EXP)", value="\n".join(exp_lines[:15])[:1000], inline=False)
        if reset_lines:
            emb.add_field(name="🔄 โค้ดรีเซ็ตสแตทฟรี (Stat Reset)", value="\n".join(reset_lines[:10])[:1000], inline=False)
        if other_lines:
            emb.add_field(name="💰 โค้ดรางวัลและฉายาอื่นๆ", value="\n".join(other_lines[:10])[:1000], inline=False)
    else:
        emb.description = (
            "📋 **รายการโค้ดมาตรฐานที่ใช้ได้จริง (Active Codes)**\n"
            "> ก๊อปปี้โค้ดด้านล่างไปกรอกที่ไอคอนรูปของขวัญ 🎁 ในเกมได้เลยครับ"
        )
        emb.add_field(
            name="⚡ โค้ดคูณ XP 2 เท่า (2x EXP)",
            value="\n".join(f"• `{c}` — {r}" for c, r in FALLBACK_BLOX_CODES["exp"]),
            inline=False
        )
        emb.add_field(
            name="🔄 โค้ดรีเซ็ตสแตทฟรี (Stat Reset)",
            value="\n".join(f"• `{c}` — {r}" for c, r in FALLBACK_BLOX_CODES["reset"]),
            inline=False
        )
        emb.add_field(
            name="💰 โค้ดเงิน Beli & ฉายา",
            value="\n".join(f"• `{c}` — {r}" for c, r in FALLBACK_BLOX_CODES["beli"]),
            inline=False
        )

    emb.set_footer(text="อัปเดตข้อมูลโค้ดอัตโนมัติ • โค้ดพิมพ์เล็ก-ใหญ่มีผลตอนกรอก")
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="ดูหน้าเว็บโค้ดทางการ", emoji="🌐", url="https://blox-fruits.fandom.com/wiki/Codes", style=discord.ButtonStyle.link))
    await interaction.followup.send(embed=emb, view=view)


# ---------------------------------------------------------------------
# 2. Party Finder / LFG System (/party)
# ---------------------------------------------------------------------
class PartyRecruitView(discord.ui.View):
    def __init__(self, activity: str, max_slots: int, note: str, host: discord.Member):
        super().__init__(timeout=None)
        self.activity = activity
        self.max_slots = max_slots
        self.note = note
        self.host = host
        self.members: List[int] = [host.id]
        self.closed = False

    def build_embed(self) -> discord.Embed:
        full = len(self.members) >= self.max_slots
        color = GREEN if full else ( RED if self.closed else 0x5865F2 )
        status_text = "✅ คนครบแล้ว!" if full else ("🔒 ปิดรับแล้ว" if self.closed else f"⏳ กำลังหาคน ({len(self.members)}/{self.max_slots})")

        emb = discord.Embed(
            title=f"⚔️ ปาร์ตี้หาเพื่อน: {self.activity}",
            description=f"**สถานะปาร์ตี้:** {status_text}\n" + (f"> 📝 **หมายเหตุ:** {self.note}" if self.note else "> กดปุ่มด้านล่างเพื่อเข้า/ออกปาร์ตี้ได้ทันที"),
            color=color,
            timestamp=discord.utils.utcnow()
        )
        slot_lines = []
        for idx in range(self.max_slots):
            if idx < len(self.members):
                uid = self.members[idx]
                badge = "👑 (หัวตี้)" if uid == self.host.id else "⚔️ (พร้อมลุย)"
                slot_lines.append(f"`#{idx+1}` <@{uid}> {badge}")
            else:
                slot_lines.append(f"`#{idx+1}` *--- ว่าง (กดเข้าร่วมได้เลย) ---*")

        emb.add_field(name=f"👥 สมาชิกในปาร์ตี้ ({len(self.members)}/{self.max_slots})", value="\n".join(slot_lines), inline=False)
        emb.set_footer(text=f"สร้างปาร์ตี้โดย {self.host.display_name}")
        return emb

    @discord.ui.button(label="เข้าร่วม / ออกปาร์ตี้", emoji="⚔️", style=discord.ButtonStyle.primary)
    async def toggle_join(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.closed:
            await interaction.response.send_message("ปาร์ตี้นี้ปิดไปแล้วครับ", ephemeral=True)
            return

        uid = interaction.user.id
        if uid == self.host.id:
            await interaction.response.send_message("คุณเป็นหัวหน้าปาร์ตี้อยู่แล้ว หากต้องการยกเลิกให้กดปุ่ม 'ยุบปาร์ตี้'", ephemeral=True)
            return

        if uid in self.members:
            self.members.remove(uid)
            await interaction.response.edit_message(embed=self.build_embed(), view=self)
            await interaction.followup.send("คุณออกจากปาร์ตี้แล้ว", ephemeral=True)
        else:
            if len(self.members) >= self.max_slots:
                await interaction.response.send_message("❌ ปาร์ตี้นี้คนครบเต็มจำนวนแล้วครับ!", ephemeral=True)
                return
            self.members.append(uid)
            await interaction.response.edit_message(embed=self.build_embed(), view=self)
            if len(self.members) >= self.max_slots:
                mentions = " ".join(f"<@{m}>" for m in self.members)
                await interaction.channel.send(f"🔥 **ปาร์ตี้ `{self.activity}` คนครบ {self.max_slots} คนแล้ว!** เตรียมตัวเข้าเกมกันได้เลยครับ: {mentions}")
            else:
                await interaction.followup.send(f"✅ เข้าร่วมปาร์ตี้ **{self.activity}** เรียบร้อยแล้ว!", ephemeral=True)

    @discord.ui.button(label="เรียกทุกคนเริ่มลุย!", emoji="🚀", style=discord.ButtonStyle.success)
    async def ping_party(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id:
            await interaction.response.send_message("เฉพาะหัวหน้าปาร์ตี้เท่านั้นที่กดเรียกเริ่มได้ครับ", ephemeral=True)
            return
        mentions = " ".join(f"<@{m}>" for m in self.members)
        await interaction.response.send_message(f"🚀 **หัวตี้เรียกตัวรวมพลปาร์ตี้ `{self.activity}` แล้ว!** เข้าเกมมาเจอกันได้เลย: {mentions}")

    @discord.ui.button(label="ยุบปาร์ตี้", emoji="✖️", style=discord.ButtonStyle.danger)
    async def close_party(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host.id and not interaction.user.guild_permissions.manage_messages:
            await interaction.response.send_message("เฉพาะหัวหน้าปาร์ตี้หรือแอดมินเท่านั้นที่ยุบปาร์ตี้ได้", ephemeral=True)
            return
        self.closed = True
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(embed=self.build_embed(), view=self)


@bot.tree.command(name="party", description="สร้างการ์ดหาเพื่อนลงดันเจี้ยน ล่าบอส หรือทำเผ่า V4 พร้อมปุ่มกดเข้าตี้")
@app_commands.describe(
    activity="ชื่อกิจกรรม เช่น ล่า Leviathan, ลง Raid พระ, ทำเผ่า V4",
    slots="จำนวนคนทั้งหมดที่ต้องการ (2-12 คน)",
    note="ข้อความเพิ่มเติม เช่น มีเรือ Beast Hunter แล้ว หรือขอคนมีผลพระ"
)
@app_commands.guild_only()
async def create_party(interaction: discord.Interaction, activity: str, slots: app_commands.Range[int, 2, 12] = 5, note: Optional[str] = ""):
    view = PartyRecruitView(activity.strip()[:80], slots, (note or "").strip()[:200], interaction.user)
    await interaction.response.send_message(embed=view.build_embed(), view=view)


# ---------------------------------------------------------------------
# 3. Personal & Boss/Gacha Reminder Timer (/remind)
# ---------------------------------------------------------------------
@bot.tree.command(name="remind", description="ตั้งเวลาแจ้งเตือนส่วนตัว เช่น เตือนสุ่มผลปีศาจครบ 2 ชม. หรือเตือนเวลาบอสเกิด")
@app_commands.describe(
    minutes="จำนวนนาทีที่ต้องการให้เตือน (เช่น 120 = 2 ชั่วโมง)",
    message="เรื่องที่ต้องการให้เตือน เช่น ไปสุ่มผลปีศาจกับ NPC Zioles"
)
async def set_reminder(interaction: discord.Interaction, minutes: app_commands.Range[int, 1, 10080], message: str):
    target_ts = int(time.time() + minutes * 60)
    emb = discord.Embed(
        title="⏰ ตั้งเวลาแจ้งเตือนสำเร็จ!",
        description=(
            f"📌 **เรื่องที่เตือน:** {message}\n"
            f"⏳ **จะแจ้งเตือนเมื่อ:** <t:{target_ts}:R> (<t:{target_ts}:t>)"
        ),
        color=0x00D2D3,
        timestamp=discord.utils.utcnow()
    )
    emb.set_footer(text="บอทจะส่งข้อความแจ้งเตือนหาคุณทันทีเมื่อครบเวลา")
    await interaction.response.send_message(embed=emb, ephemeral=True)

    async def fire_reminder():
        await asyncio.sleep(minutes * 60)
        alert_emb = discord.Embed(
            title="🔔 ถึงเวลาที่คุณตั้งเตือนไว้แล้ว!",
            description=f"### 📌 {message}\n> ตั้งเตือนไว้เมื่อ {dur(minutes * 60)}ที่แล้ว",
            color=GOLD,
            timestamp=discord.utils.utcnow()
        )
        try:
            await interaction.user.send(content=f"{interaction.user.mention} แจ้งเตือนตามเวลาที่ตั้งไว้ครับ!", embed=alert_emb)
        except discord.HTTPException:
            if interaction.channel:
                try:
                    await interaction.channel.send(content=f"🔔 {interaction.user.mention} ถึงเวลาที่ตั้งเตือนไว้แล้ว!", embed=alert_emb)
                except discord.HTTPException:
                    pass

    asyncio.create_task(fire_reminder())


# ---------------------------------------------------------------------
# 4. Interactive Item Auction System (/auction)
# ---------------------------------------------------------------------
class CustomBidModal(discord.ui.Modal, title="เสนอราคาประมูล (Custom Bid)"):
    amount_input = discord.ui.TextInput(label="ใส่จำนวนราคาที่ต้องการบิด (ตัวเลขเท่านั้น)", placeholder="เช่น 5000000", max_length=15)

    def __init__(self, auction_view: "AuctionView"):
        super().__init__()
        self.auction_view = auction_view

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.amount_input.value.replace(",", "").strip()
        if not raw.isdigit():
            await interaction.response.send_message("❌ กรุณาใส่เป็นตัวเลขเท่านั้น", ephemeral=True)
            return
        await self.auction_view.process_bid(interaction, int(raw))


class AuctionView(discord.ui.View):
    def __init__(self, item_name: str, start_price: int, min_increment: int, currency: str, end_ts: int, seller: discord.Member):
        super().__init__(timeout=None)
        self.item_name = item_name
        self.current_price = start_price
        self.min_increment = min_increment
        self.currency = currency
        self.end_ts = end_ts
        self.seller = seller
        self.top_bidder: Optional[int] = None
        self.bid_count = 0
        self.ended = False

    def build_embed(self) -> discord.Embed:
        color = GRAY if self.ended else GOLD
        title_prefix = "🔨 [ปิดประมูลแล้ว]" if self.ended else "🔨 เปิดประมูลไอเทม (LIVE AUCTION)"
        emb = discord.Embed(title=f"{title_prefix}: {self.item_name}", color=color, timestamp=discord.utils.utcnow())
        emb.description = (
            f"### 💰 ราคาปัจจุบัน: **{self.current_price:,} {self.currency}**\n"
            f"> 📈 บิดเพิ่มขั้นต่ำครั้งละ: `+{self.min_increment:,} {self.currency}`"
        )
        bidder_str = f"<@{self.top_bidder}>" if self.top_bidder else "ยังไม่มีผู้เสนอราคา"
        emb.add_field(name="👑 ผู้ถือราคาสูงสุด", value=bidder_str, inline=True)
        emb.add_field(name="📊 จำนวนครั้งที่บิด", value=f"**{self.bid_count} ครั้ง**", inline=True)
        emb.add_field(name="👤 ผู้เปิดประมูล", value=self.seller.mention, inline=True)
        if not self.ended:
            emb.add_field(name="⏳ ปิดประมูลในอีก", value=f"<t:{self.end_ts}:R> (<t:{self.end_ts}:t>)", inline=False)
        emb.set_footer(text="กดปุ่มด้านล่างเพื่อบิดราคาแข่งกันแบบเรียลไทม์")
        return emb

    async def process_bid(self, interaction: discord.Interaction, new_price: int):
        if self.ended or time.time() >= self.end_ts:
            await interaction.response.send_message("❌ การประมูลนี้สิ้นสุดลงแล้วครับ", ephemeral=True)
            return
        if interaction.user.id == self.seller.id:
            await interaction.response.send_message("❌ ผู้เปิดประมูลไม่สามารถบิดสินค้าของตัวเองได้ครับ", ephemeral=True)
            return

        required = self.current_price if self.top_bidder is None else (self.current_price + self.min_increment)
        if new_price < required:
            await interaction.response.send_message(f"❌ ราคาที่เสนอต้องไม่ต่ำกว่า **{required:,} {self.currency}**", ephemeral=True)
            return

        prev_bidder = self.top_bidder
        self.current_price = new_price
        self.top_bidder = interaction.user.id
        self.bid_count += 1

        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        alert_txt = f"💸 {interaction.user.mention} เสนอราคาประมูล **{self.item_name}** ขึ้นเป็น **{self.current_price:,} {self.currency}**!"
        if prev_bidder and prev_bidder != interaction.user.id:
            alert_txt += f" (แซงหน้า <@{prev_bidder}>!)"
        await interaction.followup.send(alert_txt)

    @discord.ui.button(label="บิดเพิ่มขั้นต่ำทันที", emoji="💰", style=discord.ButtonStyle.success)
    async def quick_bid(self, interaction: discord.Interaction, button: discord.ui.Button):
        next_amt = self.current_price if self.top_bidder is None else (self.current_price + self.min_increment)
        await self.process_bid(interaction, next_amt)

    @discord.ui.button(label="ระบุราคาบิดเอง", emoji="💎", style=discord.ButtonStyle.primary)
    async def custom_bid(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.ended:
            await interaction.response.send_message("❌ การประมูลนี้จบลงแล้ว", ephemeral=True)
            return
        await interaction.response.send_modal(CustomBidModal(self))

    @discord.ui.button(label="จบประมูล", emoji="🛑", style=discord.ButtonStyle.danger)
    async def stop_auction(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.seller.id and not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("เฉพาะผู้เปิดประมูลหรือแอดมินเท่านั้นที่กดจบได้", ephemeral=True)
            return
        self.ended = True
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(embed=self.build_embed(), view=self)
        if self.top_bidder:
            await interaction.followup.send(f"🎊 **ปิดการประมูล `{self.item_name}`!** ผู้ชนะคือ <@{self.top_bidder}> ในราคา **{self.current_price:,} {self.currency}** ติดต่อ {self.seller.mention} ได้เลยครับ!")
        else:
            await interaction.followup.send(f"🔨 ปิดการประมูล `{self.item_name}` โดยไม่มีผู้เสนอราคา")


@bot.tree.command(name="auction", description="เปิดประมูลไอเทมหรือผลปีศาจแบบเรียลไทม์ พร้อมปุ่มกดบิดราคา")
@app_commands.describe(
    item="ชื่อไอเทมหรือผลปีศาจที่นำมาประมูล",
    start_price="ราคาเริ่มต้น เช่น 100",
    min_bid="บิดเพิ่มขั้นต่ำครั้งละเท่าไหร่ เช่น 20",
    minutes="เวลาเปิดประมูล (นาที) เช่น 30",
    currency="หน่วยเงิน เช่น บาท, Beli, Robux"
)
@app_commands.guild_only()
async def start_auction(interaction: discord.Interaction, item: str, start_price: app_commands.Range[int, 1, 1000000000], min_bid: app_commands.Range[int, 1, 100000000] = 10, minutes: app_commands.Range[int, 1, 1440] = 30, currency: str = "บาท"):
    end_ts = int(time.time() + minutes * 60)
    view = AuctionView(item.strip()[:100], start_price, min_bid, currency.strip()[:20], end_ts, interaction.user)
    await interaction.response.send_message(embed=view.build_embed(), view=view)
    msg = await interaction.original_response()

    async def auto_close_auction():
        await asyncio.sleep(minutes * 60)
        if view.ended:
            return
        view.ended = True
        for child in view.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        try:
            await msg.edit(embed=view.build_embed(), view=view)
            if view.top_bidder:
                await msg.reply(f"🎊 **หมดเวลาประมูล `{item}`!** ผู้ชนะการประมูลคือ <@{view.top_bidder}> ด้วยราคา **{view.current_price:,} {currency}** ติดต่อรับของกับ {interaction.user.mention} ได้เลยครับ!")
            else:
                await msg.reply(f"⏰ หมดเวลาประมูล `{item}` (ไม่มีผู้เข้าร่วมเสนอราคา)")
        except discord.HTTPException:
            pass

    asyncio.create_task(auto_close_auction())


# ---------------------------------------------------------------------
# 5. Instant QR Code Generator (/qrcode)
# ---------------------------------------------------------------------
@bot.tree.command(name="qrcode", description="สร้างภาพ QR Code สวยๆ จากลิงก์เซิร์ฟเวอร์ VIP หรือข้อความใดก็ได้")
@app_commands.describe(
    link="ลิงก์เซิร์ฟเวอร์ VIP Roblox หรือข้อความที่ต้องการทำเป็น QR Code",
    title="หัวข้อของการ์ด QR Code (ไม่บังคับ)"
)
async def make_qrcode(interaction: discord.Interaction, link: str, title: Optional[str] = "📱 สแกน QR Code เพื่อเปิดลิงก์"):
    encoded = urllib.parse.quote(link.strip())
    qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=400x400&margin=12&data={encoded}"

    emb = discord.Embed(
        title=title[:200],
        description=f"> 🔗 **ข้อมูล/ลิงก์:** {link[:500]}\n> ใช้กล้องมือถือสแกนภาพ QR Code ด้านล่างเพื่อเข้าลิงก์ได้ทันทีครับ",
        color=0x5865F2,
        timestamp=discord.utils.utcnow()
    )
    emb.set_image(url=qr_url)
    emb.set_footer(text=f"สร้างโดย {interaction.user.display_name} • QR Generator")
    await interaction.response.send_message(embed=emb)

@bot.tree.command(name="trade", description="คำนวณความคุ้มค่าการเทรดผลปีศาจ Blox Fruits (Win / Fair / Lose)")
@app_commands.describe(
    offer="ผลฝั่งคุณ (คั่นด้วยลูกน้ำ สูงสุด 4 ผล) เช่น Dragon, Buddha",
    request="ผลฝั่งตรงข้าม (คั่นด้วยลูกน้ำ สูงสุด 4 ผล) เช่น Kitsune, Dough"
)
async def trade_calc(interaction: discord.Interaction, offer: str, request: str):
    my_fruits = resolve_fruit_list(offer)
    their_fruits = resolve_fruit_list(request)

    if not my_fruits or not their_fruits:
        await interaction.response.send_message(
            "❌ ไม่พบชื่อผลปีศาจที่ระบุ โปรดพิมพ์ชื่อผลภาษาอังกฤษคั่นด้วยลูกน้ำ เช่น `Dragon, Buddha`",
            ephemeral=True
        )
        return

    my_val = sum(FRUIT_TRADE_VALUES.get(f, (1.0, 100000))[0] for f in my_fruits)
    my_beli = sum(FRUIT_TRADE_VALUES.get(f, (1.0, 100000))[1] for f in my_fruits)

    their_val = sum(FRUIT_TRADE_VALUES.get(f, (1.0, 100000))[0] for f in their_fruits)
    their_beli = sum(FRUIT_TRADE_VALUES.get(f, (1.0, 100000))[1] for f in their_fruits)

    diff = their_val - my_val
    pct_diff = (diff / max(my_val, 0.01)) * 100

    if pct_diff > 10:
        verdict = "🟢 **คุ้มมาก! (WIN / W)** — ฝั่งตรงข้ามให้มูลค่าสูงกว่าคุณ"
        color = GREEN
    elif pct_diff < -10:
        verdict = "🔴 **ขาดทุน! (LOSE / L)** — ผลของคุณมีมูลค่าตลาดสูงกว่ามาก"
        color = RED
    else:
        verdict = "⚖️ **ยุติธรรม / เท่าทุน (FAIR / F)** — มูลค่าทั้งสองฝั่งใกล้เคียงกัน"
        color = GOLD

    # Check 40% Beli price difference rule in Blox Fruits trading table
    max_beli = max(my_beli, their_beli)
    min_beli = min(my_beli, their_beli)
    beli_diff_pct = ((max_beli - min_beli) / max(max_beli, 1)) * 100
    beli_ok = "✅ วางเทรดได้เลย (ราคา Beli ต่างกันไม่เกิน 40%)" if beli_diff_pct <= 40 else f"⚠️ วางเทรดไม่ได้ทันที (ราคา Beli ต่างกัน {beli_diff_pct:.0f}% ต้องเติมผลรองให้ห่างไม่เกิน 40%)"

    emb = discord.Embed(title="⚖️ คำนวณความคุ้มค่าการเทรด (Blox Fruits Trade)", color=color, timestamp=discord.utils.utcnow())
    emb.description = f"### ผลการประเมิน: {verdict}"

    my_lines = [f"• **{f}** (มูลค่าตลาด `{FRUIT_TRADE_VALUES[f][0]:g}M`)" for f in my_fruits]
    their_lines = [f"• **{f}** (มูลค่าตลาด `{FRUIT_TRADE_VALUES[f][0]:g}M`)" for f in their_fruits]

    emb.add_field(
        name=f"📤 ฝั่งของคุณ (รวม {my_val:g}M)",
        value="\n".join(my_lines) + f"\n💰 ราคาในเกม: `${my_beli:,}`",
        inline=True
    )
    emb.add_field(
        name=f"📥 ฝั่งตรงข้าม (รวม {their_val:g}M)",
        value="\n".join(their_lines) + f"\n💰 ราคาในเกม: `${their_beli:,}`",
        inline=True
    )
    emb.add_field(name="📊 ส่วนต่างมูลค่าตลาด", value=f"`{diff:+g}M` ({pct_diff:+.1f}%)", inline=False)
    emb.add_field(name="🛡️ กฎโต๊ะเทรด 40% (Beli Check)", value=beli_ok, inline=False)
    emb.set_footer(text="อ้างอิงมูลค่าตลาดการเทรด Blox Fruits ล่าสุด")
    await interaction.response.send_message(embed=emb)


class GiveawayView(discord.ui.View):
    def __init__(self, prize: str, end_ts: int, winners_count: int, host: discord.Member):
        super().__init__(timeout=None)
        self.prize = prize
        self.end_ts = end_ts
        self.winners_count = winners_count
        self.host = host
        self.participants = set()
        self.ended = False

    @discord.ui.button(label="เข้าร่วมลุ้นรางวัล (0)", emoji="🎉", style=discord.ButtonStyle.primary)
    async def join_giveaway(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.ended:
            await interaction.response.send_message("กิจกรรมนี้จบลงแล้วครับ", ephemeral=True)
            return

        uid = interaction.user.id
        if uid in self.participants:
            self.participants.remove(uid)
            msg = "คุณได้ยกเลิกการเข้าร่วมกิจกรรมแล้ว"
        else:
            self.participants.add(uid)
            msg = f"🎉 คุณเข้าร่วมลุ้นรางวัล **{self.prize}** เรียบร้อยแล้ว!"

        button.label = f"เข้าร่วมลุ้นรางวัล ({len(self.participants)})"
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(msg, ephemeral=True)


@bot.tree.command(name="giveaway", description="จัดกิจกรรมสุ่มแจกของรางวัลอัตโนมัติ (Giveaway)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(
    prize="ชื่อของรางวัล เช่น ผล Kitsune ถาวร หรือ ไก่ตัน 1 ไอดี",
    minutes="ระยะเวลาเปิดรับ (นาที) เช่น 60",
    winners="จำนวนผู้โชคดี เช่น 1"
)
@app_commands.guild_only()
async def start_giveaway(interaction: discord.Interaction, prize: str, minutes: app_commands.Range[int, 1, 10080] = 60, winners: app_commands.Range[int, 1, 20] = 1):
    end_ts = int(time.time() + minutes * 60)
    view = GiveawayView(prize, end_ts, winners, interaction.user)

    emb = discord.Embed(
        title="🎁 กิจกรรมแจกของรางวัล (GIVEAWAY)!",
        description=(
            f"### 🏆 รางวัล: **{prize}**\n"
            f"> กดที่ปุ่ม **'🎉 เข้าร่วมลุ้นรางวัล'** ด้านล่างเพื่อลงชื่อลุ้นรับรางวัลได้ทันที!"
        ),
        color=0x9B59B6,
        timestamp=discord.utils.utcnow()
    )
    emb.add_field(name="👑 จัดกิจกรรมโดย", value=interaction.user.mention, inline=True)
    emb.add_field(name="🏅 จำนวนรางวัล", value=f"**{winners} รางวัล**", inline=True)
    emb.add_field(name="⏳ ประกาศผลในอีก", value=f"<t:{end_ts}:R> (<t:{end_ts}:t>)", inline=False)
    emb.set_footer(text="ระบบสุ่มผู้โชคดีอัตโนมัติเมื่อครบกำหนดเวลา")

    await interaction.response.send_message(embed=emb, view=view)
    msg = await interaction.original_response()

    async def finish_giveaway():
        await asyncio.sleep(minutes * 60)
        view.ended = True
        for item in view.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True

        pool = list(view.participants)
        if not pool:
            end_emb = discord.Embed(
                title="🎁 กิจกรรมแจกของรางวัลจบลงแล้ว",
                description=f"รางวัล: **{prize}**\n❌ ไม่มีผู้กดเข้าร่วมกิจกรรมในรอบนี้",
                color=GRAY,
                timestamp=discord.utils.utcnow()
            )
            try:
                await msg.edit(embed=end_emb, view=view)
            except discord.HTTPException:
                pass
            return

        chosen = random.sample(pool, k=min(winners, len(pool)))
        winner_mentions = ", ".join(f"<@{uid}>" for uid in chosen)

        end_emb = discord.Embed(
            title="🎊 ประกาศผลผู้โชคดีกิจกรรม Giveaway!",
            description=(
                f"### 🏆 รางวัล: **{prize}**\n"
                f"🎉 **ผู้โชคดีได้แก่:** {winner_mentions}\n"
                f"👥 ผู้เข้าร่วมทั้งหมด: **{len(pool)} คน**"
            ),
            color=GOLD,
            timestamp=discord.utils.utcnow()
        )
        end_emb.set_footer(text=f"จัดโดย {interaction.user.display_name}")

        try:
            await msg.edit(embed=end_emb, view=view)
            await msg.reply(f"🎉 ขอแสดงความยินดีกับ {winner_mentions} ที่ได้รับรางวัล **{prize}**! ติดต่อรับรางวัลได้ที่ {interaction.user.mention} เลยครับ")
        except discord.HTTPException:
            pass

    asyncio.create_task(finish_giveaway())

@bot.tree.command(name="translate", description="แปลภาษาข้อความด้วย AI อัจฉริยะ")
@app_commands.describe(text="ข้อความที่ต้องการแปล", target="ภาษาปลายทาง เช่น ไทย, อังกฤษ, ญี่ปุ่น")
async def translate_text(interaction: discord.Interaction, text: str, target: str = "ไทย"):
    await interaction.response.defer()
    key = (GEMINI_API_KEY or os.getenv("GEMINI_API_KEY") or "").strip()
    translated = ""

    if key:
        prompt = f"Please translate the following text into {target}. Return ONLY the translated text without explanations:\n\n{text}"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1000}
        }
        try:
            async with bot.session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status == 200:
                    res = await resp.json()
                    candidates = res.get("candidates", [])
                    if candidates and "content" in candidates[0]:
                        translated = candidates[0]["content"]["parts"][0]["text"].strip()
        except Exception:
            pass

    if not translated:
        try:
            enc_text = urllib.parse.quote(text)
            tl_code = "th" if "ไทย" in target else "en"
            gt_url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl={tl_code}&dt=t&q={enc_text}"
            async with bot.session.get(gt_url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    j = await resp.json()
                    translated = "".join(part[0] for part in j[0] if part and part[0])
        except Exception as e:
            translated = f"❌ เกิดข้อผิดพลาดในการแปล: {e}"

    if not translated:
        translated = "ขออภัยครับ ไม่สามารถแปลข้อความนี้ได้ในขณะนี้"

    emb = discord.Embed(title="🌐 แปลภาษา (Translation)", color=0x5865F2, timestamp=discord.utils.utcnow())
    emb.add_field(name="📝 ข้อความต้นฉบับ", value=f"> {text[:1000]}", inline=False)
    emb.add_field(name=f"🎯 คำแปล ({target})", value=f"**{translated[:1000]}**", inline=False)
    emb.set_footer(text="ระบบแปลภาษาอัจฉริยะ")
    await interaction.followup.send(embed=emb)


@bot.tree.command(name="download", description="ดึงลิงก์ดาวน์โหลดคลิปวิดีโอจาก TikTok, Shorts, Reels, Twitter")
@app_commands.describe(url="วางลิงก์คลิปวิดีโอที่ต้องการดาวน์โหลด")
async def download_video(interaction: discord.Interaction, url: str):
    if not HAS_YTDL:
        await interaction.response.send_message(
            "⚠️ ระบบดาวน์โหลดคลิปยังไม่พร้อมใช้งาน: โฮสต์ยังไม่ได้ติดตั้ง `yt-dlp`\n"
            "ให้ผู้ดูแลรันคำสั่ง `pip install -U yt-dlp` บนเครื่องก่อนครับ",
            ephemeral=True
        )
        return

    await interaction.response.defer()
    clean_url = url.strip()

    ydl_opts = {
        'format': 'best[ext=mp4]/best',
        'quiet': True,
        'no_warnings': True,
    }

    loop = asyncio.get_running_loop()

    def extract():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(clean_url, download=False)

    try:
        info = await loop.run_in_executor(None, extract)
    except Exception as e:
        await interaction.followup.send(f"❌ ไม่สามารถดึงคลิปจากลิงก์นี้ได้ โปรดตรวจสอบว่าเป็นคลิปสาธารณะหรือไม่\n> รายละเอียด: `{str(e)[:150]}`")
        return

    if not info:
        await interaction.followup.send("❌ ไม่พบข้อมูลวิดีโอในลิงก์ที่ระบุ")
        return

    title = info.get("title", "คลิปวิดีโอ")
    direct_video_url = info.get("url") or info.get("webpage_url") or clean_url
    duration = info.get("duration", 0)
    uploader = info.get("uploader") or info.get("channel") or "ไม่ระบุ"
    thumbnail = info.get("thumbnail")

    emb = discord.Embed(
        title=f"🎬 {title[:200]}",
        description=(
            "> บอทได้ดึงลิงก์ดาวน์โหลดคลิปวิดีโอให้เรียบร้อยแล้วครับ!\n"
            "> กดที่ปุ่มสีฟ้าด้านล่างเพื่อเปิดหรือบันทึกไฟล์วิดีโอลงเครื่องได้ทันที"
        ),
        color=0x57F287,
        url=direct_video_url,
        timestamp=discord.utils.utcnow()
    )
    if thumbnail:
        emb.set_thumbnail(url=thumbnail)
    if duration:
        emb.add_field(name="⏱️ ความยาว", value=dur(duration), inline=True)
    emb.add_field(name="👤 ช่อง/ผู้ลงคลิป", value=f"**{uploader}**", inline=True)
    emb.set_footer(text="Video Downloader • รองรับ TikTok, YouTube Shorts, Reels, Twitter/X")

    view = DownloadButtonView(direct_video_url)
    await interaction.followup.send(embed=emb, view=view)

@bot.tree.command(name="clear", description="ลบข้อความในห้องนี้อย่างรวดเร็ว (Purge Messages)")
@app_commands.default_permissions(manage_messages=True)
@app_commands.describe(amount="จำนวนข้อความที่ต้องการลบ (1-100)")
@app_commands.guild_only()
async def clear_messages(interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100]):
    await interaction.response.defer(ephemeral=True)
    try:
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(f"🗑️ ลบข้อความไปแล้ว **{len(deleted)}** ข้อความสำเร็จ", ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send("❌ บอทไม่มีสิทธิ์ Manage Messages (จัดการข้อความ) ในห้องนี้ โปรดตรวจสอบยศบอท", ephemeral=True)
    except discord.HTTPException as e:
        await interaction.followup.send(f"❌ เกิดข้อผิดพลาดในการลบข้อความ: {e}", ephemeral=True)


# ---------------------------------------------------------------------
# Voice Music System
# ---------------------------------------------------------------------
def play_next_song(guild: discord.Guild):
    player = get_music_player(guild.id)
    if not player.queue:
        player.is_playing = False
        player.current = None
        return

    player.is_playing = True
    player.current = player.queue.pop(0)

    ffmpeg_options = {
        'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
        'options': '-vn'
    }

    try:
        source = discord.FFmpegPCMAudio(player.current['url'], **ffmpeg_options)
        player.voice_client.play(source, after=lambda e: play_next_song(guild))
    except Exception as e:
        print("Music playback error:", e)
        play_next_song(guild)


@bot.tree.command(name="play", description="เปิดเพลงจาก YouTube หรือชื่อเพลงในห้องเสียง")
@app_commands.describe(query="ชื่อเพลงหรือลิงก์ YouTube ที่ต้องการเปิด")
@app_commands.guild_only()
async def play(interaction: discord.Interaction, query: str):
    if not HAS_YTDL:
        await interaction.response.send_message(
            "⚠️ ระบบเพลงยังไม่พร้อมใช้งาน: โฮสต์ยังไม่ได้ติดตั้งแพ็กเกจ `yt-dlp` และ `PyNaCl`\n"
            "ให้ผู้ดูแลรันคำสั่ง `pip install -U yt-dlp PyNaCl` และติดตั้ง FFmpeg บนเครื่องก่อนครับ",
            ephemeral=True
        )
        return

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.response.send_message("❌ คุณต้องเข้าห้องเสียง (Voice Channel) ก่อนใช้คำสั่งนี้", ephemeral=True)
        return

    await interaction.response.defer()
    voice_ch = interaction.user.voice.channel
    player = get_music_player(interaction.guild.id)

    if not player.voice_client or not player.voice_client.is_connected():
        try:
            player.voice_client = await voice_ch.connect()
        except Exception as e:
            await interaction.followup.send(f"❌ เชื่อมต่อห้องเสียงไม่สำเร็จ: {e}")
            return
    elif player.voice_client.channel != voice_ch:
        await player.voice_client.move_to(voice_ch)

    ydl_opts = {
        'format': 'bestaudio/best',
        'noplaylist': True,
        'default_search': 'ytsearch',
        'quiet': True,
        'no_warnings': True,
    }

    loop = asyncio.get_running_loop()
    try:
        def extract():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                return ydl.extract_info(query, download=False)
        info = await loop.run_in_executor(None, extract)
    except Exception as e:
        await interaction.followup.send(f"❌ ไม่สามารถดึงข้อมูลเพลงได้: {e}")
        return

    if 'entries' in info and info['entries']:
        info = info['entries'][0]

    song = {
        'title': info.get('title', 'Unknown Title'),
        'url': info.get('url'),
        'webpage_url': info.get('webpage_url', query),
        'duration': info.get('duration', 0),
        'thumbnail': info.get('thumbnail'),
        'requester': interaction.user.display_name
    }

    if player.is_playing:
        player.queue.append(song)
        emb = discord.Embed(title="🎵 เพิ่มเข้าคิวเพลงแล้ว", description=f"[{song['title']}]({song['webpage_url']})", color=BLUE)
        if song.get("thumbnail"):
            emb.set_thumbnail(url=song["thumbnail"])
        emb.add_field(name="ลำดับในคิว", value=f"#{len(player.queue)}", inline=True)
        emb.add_field(name="ความยาว", value=dur(song['duration']), inline=True)
        await interaction.followup.send(embed=emb)
    else:
        player.queue.append(song)
        play_next_song(interaction.guild)
        emb = discord.Embed(title="🎶 กำลังเล่นเพลง", description=f"[{song['title']}]({song['webpage_url']})", color=GREEN)
        if song.get("thumbnail"):
            emb.set_thumbnail(url=song["thumbnail"])
        emb.add_field(name="ความยาว", value=dur(song['duration']), inline=True)
        emb.add_field(name="ขอโดย", value=song['requester'], inline=True)
        await interaction.followup.send(embed=emb)


@bot.tree.command(name="pause", description="หยุดเล่นเพลงชั่วคราว")
@app_commands.guild_only()
async def pause(interaction: discord.Interaction):
    player = get_music_player(interaction.guild.id)
    if player.voice_client and player.voice_client.is_playing():
        player.voice_client.pause()
        await interaction.response.send_message("⏸️ พักการเล่นเพลงชั่วคราวแล้ว")
    else:
        await interaction.response.send_message("❌ ไม่มีเพลงที่กำลังเล่นอยู่", ephemeral=True)


@bot.tree.command(name="resume", description="เล่นเพลงต่อจากที่พักไว้")
@app_commands.guild_only()
async def resume(interaction: discord.Interaction):
    player = get_music_player(interaction.guild.id)
    if player.voice_client and player.voice_client.is_paused():
        player.voice_client.resume()
        await interaction.response.send_message("▶️ เล่นเพลงต่อแล้ว")
    else:
        await interaction.response.send_message("❌ เพลงไม่ได้ถูกพักไว้", ephemeral=True)


@bot.tree.command(name="skip", description="ข้ามเพลงปัจจุบันไปเล่นเพลงถัดไป")
@app_commands.guild_only()
async def skip(interaction: discord.Interaction):
    player = get_music_player(interaction.guild.id)
    if player.voice_client and player.voice_client.is_playing():
        player.voice_client.stop()
        await interaction.response.send_message("⏭️ ข้ามเพลงปัจจุบันแล้ว")
    else:
        await interaction.response.send_message("❌ ไม่มีเพลงที่กำลังเล่นอยู่", ephemeral=True)


@bot.tree.command(name="stop", description="หยุดเพลง เคลียร์คิวทั้งหมด และออกจากห้องเสียง")
@app_commands.guild_only()
async def stop(interaction: discord.Interaction):
    player = get_music_player(interaction.guild.id)
    player.queue.clear()
    player.is_playing = False
    player.current = None
    if player.voice_client:
        await player.voice_client.disconnect()
        player.voice_client = None
    await interaction.response.send_message("⏹️ หยุดเล่นเพลง เคลียร์คิว และออกจากห้องเสียงเรียบร้อย")


@bot.tree.command(name="queue", description="ดูรายการเพลงที่กำลังเล่นและเพลงที่อยู่ในคิว")
@app_commands.guild_only()
async def queue_list(interaction: discord.Interaction):
    player = get_music_player(interaction.guild.id)
    emb = discord.Embed(title="🎶 คิวเพลงของเซิร์ฟเวอร์", color=PURPLE)
    if player.current:
        emb.add_field(name="▶️ กำลังเล่นอยู่", value=f"[{player.current['title']}]({player.current['webpage_url']}) ({dur(player.current['duration'])})", inline=False)
    else:
        emb.description = "ไม่มีเพลงที่กำลังเล่นอยู่"

    if player.queue:
        lines = [f"**{i+1}.** [{s['title']}]({s['webpage_url']}) ({dur(s['duration'])})" for i, s in enumerate(player.queue[:10])]
        emb.add_field(name=f"คิวถัดไป ({len(player.queue)} เพลง)", value="\n".join(lines), inline=False)
    await interaction.response.send_message(embed=emb)


# ---------------------------------------------------------------------
# Live Roblox Account Checker (/check)
# ---------------------------------------------------------------------
@bot.tree.command(name="check", description="เช็กสถานะออนไลน์ของบัญชี Roblox ทันที (ไม่ต้องเพิ่มในรายการก่อน)")
@app_commands.describe(roblox="ชื่อผู้ใช้ (Username) หรือ User ID ใน Roblox")
async def check_roblox(interaction: discord.Interaction, roblox: str):
    await interaction.response.defer()
    found = await resolve_user(roblox)
    if not found:
        await interaction.followup.send(f"❌ ไม่พบบัญชี `{roblox}` ในระบบ Roblox โปรดตรวจดูชื่อหรือ ID อีกครั้ง")
        return

    uid, uname = found
    pres = await fetch_presences([uid])
    ptype, loc = pres.get(uid, (0, "")) if pres else (0, "")

    status_data = {
        2: ("🟢", "กำลังอยู่ในเกม (In Game)", 0x57F287),
        1: ("🟠", "ออนไลน์บนเว็บ/แอป (Online)", 0xFEE75C),
        0: ("🔴", "ออฟไลน์ (Offline)", 0xED4245),
        3: ("🔵", "กำลังสร้างแมพใน Studio", 0x5865F2),
    }.get(ptype, ("⚪", "ไม่ทราบสถานะ", 0x95A5A6))

    emoji, label, color = status_data
    emb = discord.Embed(
        title=f"{emoji} ข้อมูลสถานะ: {uname}",
        description=f"**สถานะปัจจุบัน:** {label}",
        color=color,
        url=f"https://www.roblox.com/users/{uid}/profile",
        timestamp=discord.utils.utcnow()
    )
    emb.add_field(name="🆔 User ID", value=f"`{uid}`", inline=True)
    if ptype == 2:
        emb.add_field(name="📍 แมพที่เล่นอยู่", value=f"**{loc or 'ซ่อนสถานที่ไว้'}**", inline=True)
    emb.add_field(name="🔗 ลิงก์โปรไฟล์", value=f"[คลิกเพื่อดูโปรไฟล์](https://www.roblox.com/users/{uid}/profile)", inline=False)

    img = await avatar_url(uid)
    if img:
        emb.set_thumbnail(url=img)
    emb.set_footer(text="ข้อมูลสดจาก Roblox Presence API")
    await interaction.followup.send(embed=emb)


# ---------------------------------------------------------------------
# Steal An Egg (แมพขโมยไข่) Commands
# ---------------------------------------------------------------------
egg_group = app_commands.Group(name="egg", description="ระบบข้อมูลและ Stock ไข่ในแมพ Steal An Egg")


async def egg_name_autocomplete(interaction: discord.Interaction, current: str):
    cur = current.strip().lower()
    matches = [name for name in EGGS_DATA if cur in name.lower() or cur in EGGS_DATA[name]["rarity"].lower()]
    return [app_commands.Choice(name=f"{EGGS_DATA[n]['emoji']} {n} ({EGGS_DATA[n]['rarity']})", value=n) for n in matches[:25]]


@egg_group.command(name="info", description="ดูรายละเอียดและอัตราความหายากของไข่ในแมพขโมยไข่")
@app_commands.describe(name="ชื่อไข่ เช่น Secret Egg, Mythic Egg, Void Egg")
@app_commands.autocomplete(name=egg_name_autocomplete)
async def egg_info(interaction: discord.Interaction, name: str):
    canonical = next((k for k in EGGS_DATA if k.lower() == name.strip().lower()), None)
    if not canonical:
        await interaction.response.send_message(f"❌ ไม่พบไข่ชื่อ `{name}` ตรวจสอบชื่อแล้วลองใหม่", ephemeral=True)
        return

    info = EGGS_DATA[canonical]
    emb = discord.Embed(title=f"{info['emoji']} {canonical}", description=info["desc"], color=info["color"], timestamp=discord.utils.utcnow())
    emb.add_field(name="🏷️ ระดับความหายาก", value=f"**{info['rarity']}**", inline=True)
    emb.add_field(name="🎲 อัตราการออก (โดยประมาณ)", value=f"**{info['rate']}**", inline=True)
    emb.set_footer(text="Steal An Egg • ระบบติดตามไข่")
    await interaction.response.send_message(embed=emb)


@egg_group.command(name="update_stock", description="แอดมินอัปเดตไข่ที่อยู่ใน Stock ตอนนี้ด้วยตนเอง")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(eggs="พิมพ์รายชื่อไข่คั่นด้วยเครื่องหมายจุลภาค เช่น Mythic Egg, Secret Egg, Void Egg")
async def egg_update_stock(interaction: discord.Interaction, eggs: str):
    await handle_stock("egg", eggs)
    await interaction.response.send_message(f"✅ อัปเดต stock ไข่สำเร็จแล้ว: **{eggs}**", ephemeral=True)


bot.tree.add_command(egg_group)

@bot.tree.command(name="eggs", description="ดู stock ไข่ล่าสุดและไข่ที่ติดตามไว้")
async def eggs(interaction: discord.Interaction):
    if not data["feeds"]["egg"]["text"]:
        await interaction.response.send_message("ยังไม่ได้รับข้อมูล stock เลย — ตรวจว่า Follow ห้องประกาศมาที่ห้อง egg-stock แล้ว", ephemeral=True)
        return
    await interaction.response.send_message(embed=stock_command_embed("egg"))


# ---------------------------------------------------------------------
# Blox Fruits Encyclopedia & Stock System
# ---------------------------------------------------------------------
fruit_group = app_commands.Group(name="fruit", description="สารานุกรมและข้อมูลผลปีศาจ Blox Fruits")


async def fruit_name_autocomplete(interaction: discord.Interaction, current: str):
    cur = current.strip().lower()
    matches = [name for name in FRUITS_DATA if cur in name.lower() or cur in FRUITS_DATA[name]["type"].lower()]
    return [app_commands.Choice(name=f"{n} ({FRUITS_DATA[n]['rarity']})", value=n) for n in matches[:25]]


@fruit_group.command(name="info", description="ดูข้อมูลผลปีศาจอย่างละเอียดพร้อมรูปภาพของจริง")
@app_commands.describe(name="ชื่อผลปีศาจ เช่น Kitsune, Dragon, Buddha, Dough")
@app_commands.autocomplete(name=fruit_name_autocomplete)
async def fruit_info(interaction: discord.Interaction, name: str):
    canonical = next((k for k in FRUITS_DATA if k.lower() == name.strip().lower()), None)
    if not canonical:
        alias_target = FRUIT_ALIAS.get(name.strip().lower())
        if alias_target and alias_target in FRUITS_DATA:
            canonical = alias_target
    if not canonical:
        await interaction.response.send_message(f"❌ ไม่พบผลปีศาจชื่อ `{name}` ตรวจสอบชื่อแล้วลองใหม่", ephemeral=True)
        return

    info = FRUITS_DATA[canonical]
    color = RARITY_COLORS.get(info["rarity"], ORANGE)
    emb = discord.Embed(title=f"🍎 {canonical} Fruit", color=color, timestamp=discord.utils.utcnow())
    emb.description = info["desc"]
    emb.add_field(name="🏷️ ระดับความหายาก", value=f"{RARITY_EMOJI.get(info['rarity'], '⚪')} **{info['rarity']}**", inline=True)
    emb.add_field(name="⚡ ประเภท", value=f"**{info['type']}**", inline=True)
    emb.add_field(name="✨ ปลุกพลัง (Awaken)", value=f"**{info['awakened']}**", inline=True)
    emb.add_field(name="💰 ราคา Beli", value=f"**{info['beli']}**", inline=True)
    emb.add_field(name="💎 ราคา Robux", value=f"**{info['robux']}**", inline=True)

    if info.get("image"):
        emb.set_thumbnail(url=info["image"])
    emb.set_footer(text="Blox Fruits Official Wiki Data")
    await interaction.response.send_message(embed=emb)


@fruit_group.command(name="list", description="ดูรายชื่อผลปีศาจทั้งหมดในเกม แยกตามระดับความหายาก")
@app_commands.describe(rarity="เลือกระดับความหายากที่ต้องการดู")
@app_commands.choices(rarity=[
    app_commands.Choice(name="ทุกระดับ (All)", value="all"),
    app_commands.Choice(name="🔴 Mythical", value="Mythical"),
    app_commands.Choice(name="🟠 Legendary", value="Legendary"),
    app_commands.Choice(name="🔵 Rare", value="Rare"),
    app_commands.Choice(name="🟢 Uncommon", value="Uncommon"),
    app_commands.Choice(name="⚪ Common", value="Common"),
])
async def fruit_list(interaction: discord.Interaction, rarity: str = "all"):
    emb = discord.Embed(title="📚 สารานุกรมผลปีศาจ Blox Fruits", color=ORANGE, timestamp=discord.utils.utcnow())
    targets = RARITY_ORDER if rarity == "all" else [rarity]
    for r in targets:
        items = [f"**{name}** ({FRUITS_DATA[name]['beli']})" for name, d in FRUITS_DATA.items() if d["rarity"] == r]
        if items:
            emb.add_field(name=f"{RARITY_EMOJI[r]} {r} ({len(items)} ผล)", value="\n".join(items), inline=False)
    emb.set_footer(text="ใช้คำสั่ง /fruit info เพื่อดูรูปภาพและรายละเอียดแต่ละผล")
    await interaction.response.send_message(embed=emb, ephemeral=True)


@fruit_group.command(name="update_stock", description="แอดมินอัปเดตผลที่อยู่ใน Stock ตอนนี้ด้วยตนเอง")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(fruits="พิมพ์รายชื่อผลคั่นด้วยเครื่องหมายจุลภาค เช่น Kitsune, Buddha, Light")
async def fruit_update_stock(interaction: discord.Interaction, fruits: str):
    await handle_stock("fruit", fruits)
    await interaction.response.send_message(f"✅ อัปเดต stock ผลปีศาจแล้ว: **{fruits}**", ephemeral=True)


bot.tree.add_command(fruit_group)


@bot.tree.command(name="fruits", description="ดู stock ผลปีศาจ Blox Fruits ล่าสุด และเวลานับถอยหลัง restock")
async def fruits(interaction: discord.Interaction):
    fd = data["feeds"]["fruit"]
    nxt = get_next_dealer_restock_ts()
    if not fd["text"]:
        emb = discord.Embed(title="🍎 Blox Fruits — ข้อมูล Stock ผลปีศาจ", color=ORANGE, timestamp=discord.utils.utcnow())
        emb.description = (
            "⏳ **รอบ Restock ของคนขายผล (Dealer) ครั้งถัดไป:**\n"
            f"> <t:{nxt}:R> (<t:{nxt}:t>)\n\n"
            "⚠️ **ยังไม่มีข้อมูล stock ในระบบตอนนี้**\n"
            "• ให้แอดมิน Follow ห้องประกาศจาก Blox Fruits Discord เข้ามาที่ห้อง `#fruit-stock`\n"
            "• หรือให้แอดมินพิมพ์อัปเดตได้ทันทีผ่านคำสั่ง `/fruit update_stock`\n"
            "• คุณสามารถดูรูปและรายละเอียดผลปีศาจได้ด้วย `/fruit info`"
        )
        emb.set_footer(text="Dealer หมุนเวียนผลทุก 4 ชั่วโมง")
        await interaction.response.send_message(embed=emb)
        return
    await interaction.response.send_message(embed=stock_command_embed("fruit"))


@bot.tree.command(name="history", description="ดูประวัติ stock ที่เคยออก (ใส่ชื่อเพื่อดูว่าเคยออกเมื่อไหร่)")
@app_commands.choices(feed=FEED_CHOICES)
async def history(interaction: discord.Interaction, feed: str, keyword: Optional[str] = None):
    rows = [e for e in data["history"] if e["feed"] == feed]
    meta = FEEDS[feed]
    emb = discord.Embed(color=meta["color"])
    if keyword:
        k = keyword.strip().lower()
        k = FRUIT_ALIAS.get(k, k).lower() if feed == "fruit" else k
        match = [e for e in rows if any(k in i.lower() for i in e["items"]) or any(k == h.lower() for h in e["hits"])]
        week = [e for e in match if time.time() - e["t"] <= 7 * 86400]
        emb.title = f"{meta['label']} — ประวัติของ {keyword.strip()}"
        lines = [f"<t:{int(e['t'])}:R>" for e in match[-10:][::-1]]
        emb.description = (f"เจอทั้งหมด **{len(match)}** ครั้งในประวัติที่เก็บไว้ • 7 วันล่าสุด **{len(week)}** ครั้ง\n\n"
                           + ("\n".join(lines) if lines else "ยังไม่เคยเจอ"))
    else:
        emb.title = f"{meta['label']} — stock ล่าสุด 10 รอบ"
        lines = []
        for e in rows[-10:][::-1]:
            names = ", ".join(e["items"][:8]) or "(อ่านรายการไม่ได้)"
            more = f" +{len(e['items']) - 8}" if len(e["items"]) > 8 else ""
            lines.append(f"<t:{int(e['t'])}:R> — {names}{more}")
        emb.description = "\n".join(lines)[:3900] or "ยังไม่มีประวัติ"
    emb.set_footer(text="เก็บประวัติล่าสุดไม่เกิน 500 รอบ")
    await interaction.response.send_message(embed=emb, ephemeral=True)


@bot.tree.command(name="uptime", description="สถิติความเสถียรของบัญชี (วันนี้ / 7 วัน / ตลอดกาล)")
@app_commands.autocomplete(account=account_ac)
async def uptime(interaction: discord.Interaction, account: Optional[str] = None):
    names = list(data["accounts"])
    if account:
        names = [n for n in names if n.lower() == account.lower()]
    if not names:
        await interaction.response.send_message("ไม่พบบัญชี", ephemeral=True)
        return
    lt = now_local()
    keys = [day_key(lt - timedelta(days=i)) for i in range(7)]
    emb = discord.Embed(title="📈 สถิติความเสถียร", color=BLUE, timestamp=discord.utils.utcnow())
    for name in names[:20]:
        today = data["days"].get(keys[0], {"acct": {}})["acct"].get(name, {})
        w_in = w_dr = w_fr = 0
        for k in keys:
            s = data["days"].get(k, {"acct": {}})["acct"].get(name)
            if s:
                w_in += s["in_game"]
                w_dr += s["drops"]
                w_fr += s["freezes"]
        L = life_stats(name)
        emb.add_field(name=name, value=(
            f"วันนี้: อยู่ในเกม {dur(today.get('in_game', 0))}\n"
            f"7 วัน: {dur(w_in)} ({w_in / (7 * 86400) * 100:.0f}%) • หลุด {w_dr} • ค้าง {w_fr}\n"
            f"ตลอดกาล: หลุด {L['drops']} • ค้าง {L['freezes']}\n"
            f"อยู่รวดเดียวนานสุด: {dur(L['longest'])}"), inline=False)
    emb.set_footer(text="เริ่มนับตั้งแต่ติดตั้งเวอร์ชันนี้ เก็บรายวัน 14 วัน")
    await interaction.response.send_message(embed=emb)


# ---- heartbeat script / mute / quiet ----
@bot.tree.command(name="script", description="สร้างสคริปต์ heartbeat สำเร็จรูปสำหรับบัญชีนั้น (ก๊อปไปวางใน VSPhone)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.autocomplete(account=account_ac)
async def script(interaction: discord.Interaction, account: str):
    name = next((n for n in data["accounts"] if n.lower() == account.lower()), None)
    if not name:
        await interaction.response.send_message("ไม่พบบัญชีนี้ เพิ่มก่อนด้วย `/account add`", ephemeral=True)
        return
    url = (PUBLIC_URL or "https://YOUR-BOT.onrender.com") + "/heartbeat"
    code = (
        "import json, time, urllib.request\n"
        f"URL = \"{url}\"\n"
        f"SECRET = \"{HEARTBEAT_SECRET}\"\n"
        f"ACCOUNT = \"{name}\"\n"
        "while True:\n"
        "    try:\n"
        "        body = json.dumps({\"secret\": SECRET, \"account\": ACCOUNT, \"info\": \"ok\"}).encode()\n"
        "        req = urllib.request.Request(URL, body, {\"Content-Type\": \"application/json\"})\n"
        "        urllib.request.urlopen(req, timeout=15).read()\n"
        "        print(\"sent\")\n"
        "    except Exception as e:\n"
        "        print(\"failed:\", e)\n"
        "    time.sleep(60)\n"
    )
    note = "" if PUBLIC_URL else "\n⚠️ ยังไม่ได้ตั้ง `PUBLIC_URL` — แก้ URL ในสคริปต์เป็นที่อยู่บอทของคุณ"
    await interaction.response.send_message(
        f"บันทึกเป็น `heartbeat.py` ใน VSPhone แล้วรัน `python3 heartbeat.py`{note}\n```python\n{code}```", ephemeral=True)


@bot.tree.command(name="mute", description="ปิดการ ping ชั่วคราว (0 = เปิดกลับ)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(minutes="จำนวนนาที")
async def mute(interaction: discord.Interaction, minutes: app_commands.Range[int, 0, 1440]):
    data["mute_until"] = time.time() + minutes * 60 if minutes else 0
    save()
    await interaction.response.send_message(f"🔕 ปิด ping {minutes} นาที" if minutes else "🔔 เปิดการ ping แล้ว", ephemeral=True)
    await update_dashboard()


@bot.tree.command(name="quiet", description="ตั้งช่วงเวลาห้ามรบกวน (ไม่ ping ในช่วงนี้ แต่ยังโพสต์แจ้งเตือน)")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(enabled="เปิด/ปิดช่วงห้ามรบกวน", start="ชั่วโมงเริ่ม 0-23 (เวลาท้องถิ่น)", end="ชั่วโมงจบ 0-23")
async def quiet(interaction: discord.Interaction, enabled: bool, start: Optional[int] = None, end: Optional[int] = None):
    q = data["quiet"]
    for v in (start, end):
        if v is not None and not 0 <= v <= 23:
            await interaction.response.send_message("ชั่วโมงต้องอยู่ระหว่าง 0-23", ephemeral=True)
            return
    q["on"] = enabled
    if start is not None:
        q["start"] = start
    if end is not None:
        q["end"] = end
    save()
    msg = (f"🌙 เปิดช่วงห้ามรบกวน {q['start']:02d}:00 – {q['end']:02d}:00 (UTC+{TZ_OFFSET_HOURS})\n"
           "ช่วงนี้บอทจะไม่ ping ยศ/แท็ก แต่ยังโพสต์แจ้งเตือน ส่วน DM ที่คนตั้งเองยังส่งตามปกติ") if enabled else "☀️ ปิดช่วงห้ามรบกวนแล้ว"
    await interaction.response.send_message(msg, ephemeral=True)
    await update_dashboard()


# ---- backup / restore ----
@bot.tree.command(name="backup", description="สำรองข้อมูลบอทตอนนี้ (ส่งเข้าห้อง tracker-backup และส่งไฟล์ให้คุณ)")
@app_commands.default_permissions(manage_guild=True)
async def backup(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    posted = await do_backup(force=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    await interaction.followup.send(
        "💾 สำรองเข้าห้อง tracker-backup แล้ว" if posted else "⚠️ ยังไม่มีห้อง tracker-backup (รัน /setup ก่อน) ส่งไฟล์ให้ตรงนี้แทน",
        file=discord.File(io.BytesIO(payload), filename="tracker_data.json"), ephemeral=True)


@bot.tree.command(name="restore", description="กู้ข้อมูลจากไฟล์ tracker_data.json ที่เคยสำรองไว้")
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(file="ไฟล์ tracker_data.json")
async def restore(interaction: discord.Interaction, file: discord.Attachment):
    await interaction.response.defer(ephemeral=True)
    if file.size > 2_000_000:
        await interaction.followup.send("ไฟล์ใหญ่ผิดปกติ (เกิน 2MB)", ephemeral=True)
        return
    try:
        obj = json.loads(await file.read())
    except Exception:
        await interaction.followup.send("อ่านไฟล์ไม่ได้ ต้องเป็น tracker_data.json ที่บอทสำรองไว้", ephemeral=True)
        return
    if not apply_backup(obj):
        await interaction.followup.send("ไฟล์นี้ไม่ใช่ข้อมูลสำรองของบอทนี้", ephemeral=True)
        return
    save()
    recover_ids()
    await update_dashboard()
    await interaction.followup.send(f"✅ กู้ข้อมูลแล้ว: {len(data['accounts'])} บัญชี", ephemeral=True)


# ---- announcements ----
announce_group = app_commands.Group(name="announce", description="ระบบประกาศ/อัปเดต",
                                    default_permissions=discord.Permissions(manage_guild=True), guild_only=True)
KIND_CHOICES = [app_commands.Choice(name=v[0], value=k) for k, v in ANNOUNCE_KINDS.items()]
PING_CHOICES = [app_commands.Choice(name="ไม่ ping", value="none"),
                app_commands.Choice(name="@everyone", value="everyone"),
                app_commands.Choice(name="@here", value="here")]


class AnnounceModal(discord.ui.Modal, title="สร้างประกาศ"):
    head = discord.ui.TextInput(label="หัวข้อ", max_length=100)
    body = discord.ui.TextInput(label="รายละเอียด", style=discord.TextStyle.paragraph, max_length=2000)
    image = discord.ui.TextInput(label="ลิงก์รูป (ไม่บังคับ)", required=False, max_length=300)

    def __init__(self, kind: str, ping: str, delay: int):
        super().__init__()
        self.kind, self.ping, self.delay = kind, ping, delay

    async def on_submit(self, interaction: discord.Interaction):
        a = {"kind": self.kind, "title": str(self.head), "body": str(self.body), "image": str(self.image).strip(),
             "ping": self.ping, "by": interaction.user.display_name}
        if not data["channels"].get("news"):
            await interaction.response.send_message("ยังไม่มีห้อง tracker-news ให้แอดมินรัน /setup ก่อน", ephemeral=True)
            return
        if self.delay > 0:
            at = time.time() + self.delay * 60
            data["scheduled"].append({"at": at, **a})
            save()
            await interaction.response.send_message(f"⏰ ตั้งเวลาส่งประกาศแล้ว: <t:{int(at)}:F> (<t:{int(at)}:R>)", ephemeral=True)
            return
        ok = await post_announce(a)
        await interaction.response.send_message("📣 ส่งประกาศแล้ว" if ok else "ส่งไม่สำเร็จ ตรวจสิทธิ์ของบอทในห้อง tracker-news", ephemeral=True)


@announce_group.command(name="new", description="เขียนประกาศ/อัปเดตใหม่ (จะเด้งหน้าต่างให้พิมพ์)")
@app_commands.describe(kind="ประเภทประกาศ", ping="ต้องการ ping ไหม", delay_minutes="ตั้งเวลาส่งล่วงหน้า (นาที) 0 = ส่งเลย")
@app_commands.choices(kind=KIND_CHOICES, ping=PING_CHOICES)
async def announce_new(interaction: discord.Interaction, kind: str = "announce", ping: str = "none",
                       delay_minutes: app_commands.Range[int, 0, 10080] = 0):
    await interaction.response.send_modal(AnnounceModal(kind, ping, delay_minutes))


@announce_group.command(name="list", description="ดูประกาศที่ตั้งเวลาไว้")
async def announce_list(interaction: discord.Interaction):
    rows = sorted(data["scheduled"], key=lambda s: s["at"])
    lines = [f"**{i}.** <t:{int(s['at'])}:F> — {s['title']}" for i, s in enumerate(rows, 1)]
    await interaction.response.send_message(
        embed=discord.Embed(title="⏰ ประกาศที่ตั้งเวลาไว้", description="\n".join(lines) or "ไม่มี", color=BLUE),
        ephemeral=True)


@announce_group.command(name="cancel", description="ยกเลิกประกาศที่ตั้งเวลาไว้ (ใส่เลขลำดับจาก /announce list)")
async def announce_cancel(interaction: discord.Interaction, number: int):
    rows = sorted(data["scheduled"], key=lambda s: s["at"])
    if not 1 <= number <= len(rows):
        await interaction.response.send_message("ไม่พบลำดับนี้", ephemeral=True)
        return
    target = rows[number - 1]
    data["scheduled"].remove(target)
    save()
    await interaction.response.send_message(f"ยกเลิก “{target['title']}” แล้ว", ephemeral=True)


bot.tree.add_command(announce_group)


# ---------------------------------------------------------------------
# startup helpers
# ---------------------------------------------------------------------
def recover_ids():
    """If the data file was lost, find the channels/role made by /setup again by name."""
    changed = False
    for g in bot.guilds:
        for key, cname in CHANNEL_NAMES.items():
            if data["channels"].get(key) and bot.get_channel(data["channels"][key]):
                continue
            ch = discord.utils.get(g.text_channels, name=cname)
            if ch:
                data["channels"][key] = ch.id
                changed = True
        if not (data["role_id"] and g.get_role(data["role_id"])):
            role = discord.utils.get(g.roles, name=ROLE_NAME)
            if role:
                data["role_id"] = role.id
                changed = True
    if changed:
        save()


async def seed_accounts():
    await bot.wait_until_ready()
    for name, who in START_ACCOUNTS.items():
        if name in data["accounts"]:
            continue
        found = await resolve_user(str(who))
        if found:
            data["accounts"][name] = {"user_id": found[0], "username": found[1]}
    save()


@bot.event
async def on_ready():
    recover_ids()
    if not boot_done.is_set():
        if await auto_restore():
            recover_ids()
        boot_done.set()
    print("=" * 55)
    print(f"Logged in as: {bot.user} (ID: {bot.user.id})")
    print(f"Tracked Roblox accounts: {len(data['accounts'])}")
    print(f"Blox Fruits Encyclopedia: {len(FRUITS_DATA)} fruits with real artwork loaded")
    print(f"Music Engine: {'Ready (yt-dlp loaded)' if HAS_YTDL else 'Disabled (install yt-dlp & PyNaCl)'}")
    print(f"Security Scanner: Ready (/audit)")
    print("=" * 55)


if __name__ == "__main__":
    if BOT_TOKEN == "PUT_BOT_TOKEN_HERE":
        raise SystemExit("ใส่โทเคนบอทที่ BOT_TOKEN ด้านบนของไฟล์ก่อน")
    bot.run(BOT_TOKEN)
