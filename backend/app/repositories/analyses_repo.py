"""SQL for the analyses table."""
import psycopg


def insert_analysis(connection: psycopg.Connection, *, original_filename: str,
                    file_size_bytes: int, total_lines: int, skipped_lines: int,
                    event_count: int) -> int:
    """Insert one completed analysis and return its ID."""
    row = connection.execute(
        """
        INSERT INTO analyses (original_filename, file_size_bytes, status,
                              total_lines, skipped_lines, event_count, completed_at)
        VALUES (%s, %s, 'completed', %s, %s, %s, now())
        RETURNING id
        """,
        (original_filename, file_size_bytes, total_lines, skipped_lines, event_count),
    ).fetchone()
    return int(row[0])

