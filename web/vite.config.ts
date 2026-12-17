import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  base: '/ai-video-studio/',
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['icons/*', 'fonts/*'],
      manifest: {
        name: 'AI Video Production Studio',
        short_name: 'AI Studio',
        description: 'Bengali-first AI video production studio',
        theme_color: '#0b1e3a',
        background_color: '#000000',
        display: 'standalone',
        start_url: '/ai-video-studio/',
        scope: '/ai-video-studio/',
        icons: []
      }
    })
  ],
  server: { host: '0.0.0.0', port: 5173 }
})