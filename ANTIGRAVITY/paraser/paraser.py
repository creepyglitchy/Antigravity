import re
import sys

print("Paste the block wrapped like html'''' ... html\"\"\"\"")
print("Press Ctrl+D (Linux/Mac) or Ctrl+Z then Enter (Windows) when done")
print("-" * 50)

content = sys.stdin.read().replace("\r\n", "\n").replace("\r", "\n")
lines = content.split("\n")

start_re = re.compile(r"^\s*html'{3,4}\s*$", re.IGNORECASE)
end_re = re.compile(r'^\s*html"{3,4}\s*$', re.IGNORECASE)

collecting = False
buffer = []

for line in lines:
    if not collecting:
        if start_re.match(line):
            collecting = True
        continue

    if end_re.match(line):
        break

    buffer.append(line)

if buffer:
    filename = "gravity.html"
    with open(filename, "w", encoding="utf-8") as f:
        f.write("\n".join(buffer).strip())
    print(f"OK: {filename} created!")
else:
    print("ERROR: No content found inside creation markers")
