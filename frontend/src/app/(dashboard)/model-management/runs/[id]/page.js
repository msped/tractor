import { Typography, Container } from "@mui/material";
import { getTrainingRunDetail } from '@/services/trainingService';
import { TrainingRunDetail } from "@/components/TrainingRunDetail";

export const metadata = { title: 'Training Run' };

export default async function TrainingRunDetailPage({ params }) {
    const { id } = await params;
    let run = null, error = null;

    try {
        run = await getTrainingRunDetail(id);
    } catch (e) {
        error = e.message;
    }

    if (error || !run) {
        return (
            <Container>
                <Typography color="error">{error || "Training run not found"}</Typography>
            </Container>
        );
    }

    return (
        <Container sx={{ mt: 2 }}>
            <TrainingRunDetail run={run} />
        </Container>
    );
}
