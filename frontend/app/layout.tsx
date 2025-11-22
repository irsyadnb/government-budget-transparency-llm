import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

const myFont = localFont({
  src: "../next/font/local/PixelatedEleganceRegular-ovyAA.ttf",
});

export const metadata: Metadata = {
  title: "APBD Explorer",
  description: "APBD Explorer for transparency",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>
        {children}
      </body>
    </html>
  );
}
