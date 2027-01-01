import { auth } from '@/auth';
import { headers } from 'next/headers';
import { NextResponse } from 'next/server';

// Where a session that can't be refreshed ends. Signing out by choice doesn't
// come through here.
export async function GET() {
    try {
        await auth.api.signOut({ headers: await headers() });
    } catch {
        // Session may already be invalid — proceed to redirect regardless
    }
    return NextResponse.redirect(new URL('/?error=SessionExpired', process.env.BETTER_AUTH_URL || 'http://localhost:3000'));
}
