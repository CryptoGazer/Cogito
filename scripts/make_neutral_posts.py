"""Generates data/neutral_posts.en.txt: 300 everyday social-media posts with no study topic.
Deterministic (seed 7). Used to measure each section's background similarity."""
import random
from pathlib import Path

TOPICS = {
    "food": ["this ramen", "grandma's lasagna", "the new taco place", "homemade sourdough", "iced matcha", "a 3am pizza"],
    "pets": ["my cat", "our golden retriever", "the neighbour's parrot", "this tiny hamster", "a very confused pug"],
    "sports": ["last night's match", "the derby", "my first half marathon", "leg day", "the penalty in the 90th minute"],
    "travel": ["Lisbon sunsets", "this beach in Crete", "a 14-hour flight", "the night train to Vienna", "hostel breakfast"],
    "music": ["the new album", "this concert", "my vinyl collection", "the festival lineup", "a song stuck in my head"],
    "fashion": ["these sneakers", "my thrifted jacket", "the new drop", "oversized hoodies", "this outfit"],
    "gaming": ["the boss fight", "ranked tonight", "the new patch", "this speedrun", "my Minecraft base"],
    "movies": ["the finale", "this trailer", "the plot twist", "season two", "that cameo"],
    "home": ["my plant shelf", "the new couch", "moving day", "this cozy corner", "IKEA instructions"],
    "weather": ["the rain today", "first snow", "this heatwave", "the fog this morning", "wind like this"],
    "friends": ["brunch with the girls", "the group chat", "my best friend's wedding", "game night", "a surprise party"],
    "fitness": ["morning yoga", "my new PR", "cold showers", "10k steps", "the gym at 6am"],
    "cars": ["my first car", "this vintage Beetle", "a road trip playlist", "parallel parking", "the car wash"],
    "shopping": ["Black Friday", "this haul", "a sale I couldn't skip", "the self-checkout", "my cart right now"],
    "beauty": ["this skincare routine", "my new haircut", "nail art", "the perfect lipstick", "a five-minute makeup look"],
}
PATTERNS = [
    "Can't stop thinking about {x} 😍",
    "Honestly {x} made my whole week",
    "Nobody talks about how good {x} is",
    "POV: you finally try {x}",
    "Rate {x} from 1 to 10 👇",
    "Me pretending I'm fine after {x} 😭",
    "Tell me you love {x} without telling me",
    "{X} hits different on a Sunday",
    "Unpopular opinion: {x} is overrated",
    "Day 3 of being obsessed with {x}",
    "Who else is here because of {x}?",
    "Tag someone who needs {x} right now",
    "Not me spending all my money on {x}",
    "This is your sign to try {x}",
    "Wait for the end… {x} 😂",
    "{X} appreciation post ✨",
    "I was not ready for {x}",
    "Storytime: what happened with {x}",
]

rnd = random.Random(7)
posts = set()
pairs = [(t, p) for t, xs in TOPICS.items() for x in xs for p in PATTERNS for t in [x]]
rnd.shuffle(pairs)
for x, p in pairs:
    posts.add(p.format(x=x, X=x[:1].upper() + x[1:]))
    if len(posts) == 300:
        break
out = Path(__file__).resolve().parents[1] / "data" / "neutral_posts.en.txt"
out.write_text("\n".join(sorted(posts)) + "\n", encoding="utf-8")
print(f"wrote {len(posts)} posts to {out}")
