"use client"

import React from 'react'
import { useRouter, usePathname } from 'next/navigation';
import { Alert, Button, Box, CircularProgress, Container } from '@mui/material'
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import { useSession } from '@/contexts/SessionContext';

export default function Layout({ children }) {
    const router = useRouter();
    const pathname = usePathname();
    const { session, isPending } = useSession();
    const isAdmin = session?.user?.isAdmin === true;

    const handleBackButton = () => {
        router.back();
    }

    const showBackButton = pathname !== '/model-management';

    if (isPending) {
        return (
            <Container sx={{ display: 'flex', justifyContent: 'center', mt: 5 }}>
                <CircularProgress />
            </Container>
        );
    }

    if (!isAdmin) {
        return (
            <Container sx={{ mt: 4 }}>
                <Alert severity="error">You do not have permission to view this page.</Alert>
            </Container>
        );
    }

    return (
        <Container maxWidth="lg" sx={{ m: 4 }}>
            {showBackButton &&<Button
                onClick={handleBackButton}
                variant="contained"
                startIcon={<ArrowBackIcon />}
                sx={{ mt: 2 }}
            >
                Back
            </Button>}
            <Box>
                {children}
            </Box>
        </Container>
    )
}
