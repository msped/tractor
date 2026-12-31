"use client"

import React from 'react';
import { Alert, CircularProgress, Container } from '@mui/material';
import { useSession } from '@/contexts/SessionContext';

export default function Layout({ children }) {
    const { session, isPending } = useSession();

    if (isPending) {
        return (
            <Container sx={{ display: 'flex', justifyContent: 'center', mt: 5 }}>
                <CircularProgress />
            </Container>
        );
    }

    if (session?.user?.isAdmin !== true) {
        return (
            <Container sx={{ mt: 4 }}>
                <Alert severity="error">You do not have permission to view this page.</Alert>
            </Container>
        );
    }

    return (
        <Container maxWidth="lg" sx={{ m: 4 }}>
            {children}
        </Container>
    );
}
