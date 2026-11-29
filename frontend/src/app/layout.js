import { Roboto } from 'next/font/google';
import { Toaster } from 'react-hot-toast';
import "./globals.css";
import { Footer } from '@/components/Footer';
import Providers from '@/app/providers'

const roboto = Roboto({
  weight: ['300', '400', '500', '700'],
  subsets: ['latin'],
  display: 'swap',
  variable: '--font-roboto',
});

// Each page sets its own `title`; it fills the template. Titles stay generic:
// no case reference or filename, which would end up in browser history.
export const metadata = {
  title: {
    template: '%s | Tractor',
    default: 'Tractor',
  },
  other: {
    'apple-mobile-web-app-title': 'Tractor',
  },
};

export default async function RootLayout({ children }) {

  return (
    <html lang="en" className={roboto.variable}>
      <body>
        <a href="#main-content" className="skip-link">Skip to main content</a>
        <Providers>
            {children}
          <Footer />
          <Toaster/>
        </Providers>
      </body>
    </html>
  );
}
