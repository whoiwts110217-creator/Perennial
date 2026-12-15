"""Simulated Life Bringer-facing adapter, not a live integration.
A report can request a diagnosis but cannot grant permissions or perform repairs.
"""
from health import health_report


def assistance_request(perennial, owner_token, app):
    report = health_report(perennial, owner_token, app)
    if report['healthy'] or report['mode'] == 'stopped':
        return None
    return {'protocol': 'perennial-assistance/1', 'from': 'perennial', 'to': 'life-bringer',
            'app': app, 'revision': report['revision'], 'operation': 'diagnostic_review',
            'message': 'Hello. Could you help review this integrity failure? Please do not modify the application.',
            'suggested_checkpoint': report['suggested_restore'], 'execution_authorized': False}
