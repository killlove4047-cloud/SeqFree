"""Bounded CSV encoding shared by read-only result endpoints."""
import csv
import io

def csv_chunks(headers, rows, *, dict_rows=False, chunk_size=64*1024):
    buf = io.StringIO()
    buf.write('\ufeff')
    if dict_rows:
        writer = csv.DictWriter(buf, fieldnames=headers, extrasaction='ignore')
        writer.writeheader()
    else:
        writer = csv.writer(buf)
        writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
        if buf.tell() >= chunk_size:
            encoded = buf.getvalue().encode('utf-8')
            for start in range(0, len(encoded), chunk_size):
                yield encoded[start:start+chunk_size]
            buf.seek(0); buf.truncate(0)
    if buf.tell():
        encoded = buf.getvalue().encode('utf-8')
        for start in range(0, len(encoded), chunk_size):
            yield encoded[start:start+chunk_size]
