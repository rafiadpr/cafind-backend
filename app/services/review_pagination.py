"""Shared pagination context for database-backed pages and the demo."""
from urllib.parse import urlencode


def pagination_context(total, page=1, page_size=20, q='', status=''):
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(1, page), pages)

    def url(target):
        return '/admin/reviews?' + urlencode({
            'page': target, 'page_size': page_size, 'q': q, 'status': status,
        })

    return {
        'total': total, 'page': page, 'page_size': page_size, 'pages': pages,
        'q': q, 'status': status,
        'start': (page - 1) * page_size + 1 if total else 0,
        'end': min(page * page_size, total),
        'previous_url': url(page - 1) if page > 1 else None,
        'next_url': url(page + 1) if page < pages else None,
    }