import React from 'react'
import { Container, Box } from '@mui/material'

export const metadata = { title: 'Control Set' };

export default function Layout({ children }) {
    return (
        <Container maxWidth="lg" sx={{ mt: 4 }}>
            <Box>
                {children}
            </Box>
        </Container>
    )
}
