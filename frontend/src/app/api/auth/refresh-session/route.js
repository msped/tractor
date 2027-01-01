import { auth } from '@/auth';
import { headers } from 'next/headers';
import { NextResponse } from 'next/server';
import { internalApiHeaders } from '@/utils/internalApi';

// Pages that fetch on the server can't set cookies, so on a 401 they come here
// to refresh the session, and are sent back to `next`.
export async function GET(request) {
    const base = process.env.BETTER_AUTH_URL || 'http://localhost:3000';
    const cases = new URL('/cases', base);
    const forceLogout = new URL('/api/auth/force-logout', base);

    try {
        const next = new URL(request.nextUrl.searchParams.get('next') || cases, base);
        const { access_token: token } = await auth.api.refreshDjangoToken({ headers: await headers() });

        // If the new token is refused too, going back would only loop.
        const host = process.env.INTERNAL_API_HOST || 'http://localhost:8000';
        const user = await fetch(`${host}/api/account/user`, {
            headers: { ...internalApiHeaders(), Authorization: `Bearer ${token}` },
            cache: 'no-store',
        });
        if (user.status === 401) return NextResponse.redirect(forceLogout);

        return NextResponse.redirect(next.origin === cases.origin ? next : cases);
    } catch (error) {
        // As in apiClient.js, only a refused refresh token ends the session.
        if (error.statusCode === 401) return NextResponse.redirect(forceLogout);
        console.error('[auth] could not refresh the session for a page:', error.message);
        return NextResponse.redirect(cases);
    }
}
