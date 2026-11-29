import { LoginComponent } from "@/components/LoginComponent";

// The root layout's title template only applies to child segments, not to a
// page in the same segment, so this one spells the whole title out.
export const metadata = { title: { absolute: 'Sign In | Tractor' } };

export default async function Home({ searchParams }) {
  const params = await searchParams;
  const socialProviders = process.env.BETTER_AUTH_MICROSOFT_CLIENT_ID
    ? [{ id: "microsoft", name: "Microsoft" }]
    : [];
  return <LoginComponent sessionError={params?.error} socialProviders={socialProviders} />;
}
