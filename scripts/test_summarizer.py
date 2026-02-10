from app.services.summarizer import SummarizerService

# build fake book: one chapter, two sections
sections = [
    {"id":"s1","title":"Intro","text":"This is the first paragraph.\n\nThis is the second paragraph with more content."},
    {"id":"s2","title":"Deep","text":"Deep discussion here. Example: the company grew 3x in two years.\n\nMore text."}
]

s = SummarizerService()
chunks = s.summarize_chunks('book1', 0, sections, target_tokens=200)
print('Chunks:', len(chunks))
for c in chunks:
    print(c.json())

synth = s.synthesize_chapter('book1', 0, chunks)
print('Chapter synth:', synth.json())

book = s.distill_book('book1', [synth])
print('Book:', book.json())

actions = s.extract_actions('book1', [synth])
print('Actions:', actions.json())
