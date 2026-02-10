import os
from app.services.ingest import BookIngestionService
from app.runner import JobRunner

# prepare a small txt file
os.makedirs('/tmp/essentia_uploads', exist_ok=True)
fpath = '/tmp/essentia_uploads/test_book.txt'
with open(fpath, 'w') as f:
    f.write('Chapter 1\n\nThis is the first chapter.\n\nIt has content.\n\nChapter 2\n\nSecond chapter content.\n\n')

b = BookIngestionService()
book_id = b.create_book_from_upload(fpath, 'Test Book', 'Author', 'en')
print('book_id', book_id)
# run runner
jr = JobRunner()
jr.run_job(book_id)
print('done')
