<script setup>
import { useUi } from '../i18n/locale.js'

const ui = useUi()
</script>

<template>
  <footer class="site-footer">
    <div class="footer-inner">
      <span>{{ ui.footerTagline }}</span>
      <a href="https://github.com/caiuswang/regin" class="footer-link focus-visible:ring">GITHUB.COM/CAIUSWANG/REGIN</a>
    </div>
  </footer>
</template>
