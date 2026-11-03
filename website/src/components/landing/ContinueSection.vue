<script setup>
import { useLocalePath, useUi } from '../../i18n/locale.js'

const lp = useLocalePath()
const ui = useUi()
</script>

<template>
  <section aria-labelledby="cta-h" data-screen-label="Continue" class="land-panel continue-panel">
    <div class="hud-bar land-hud continue-hud">
      <span>WORLD 1 CLEAR</span>
      <span>CONTINUE? ▶ YES</span>
    </div>
    <div class="level-grid continue-grid">
      <div class="continue-main">
        <h2 id="cta-h" class="continue-h2">{{ ui.continueTitle }}</h2>
        <p class="land-lead continue-lead">{{ ui.continueLead }}</p>
        <div class="land-ctas">
          <a href="https://github.com/caiuswang/regin" class="key-primary focus-visible:ring">{{ ui.cloneOnGithub }}</a>
          <RouterLink :to="lp('/getting-started')" class="land-text-link focus-visible:ring">{{ ui.continueGuide }}</RouterLink>
        </div>
      </div>
      <div class="continue-main">
        <div class="continue-fact">
          <h3 class="continue-h3">{{ ui.notTitle }}</h3>
          <p class="continue-p">{{ ui.notBody }}</p>
        </div>
        <div class="continue-fact">
          <h3 class="continue-h3">{{ ui.agentsTitle }}</h3>
          <p class="continue-p"><b class="tone-ink">{{ ui.agentsClaude }}</b>{{ ui.agentsClaudeRest }}<b class="tone-ink">{{ ui.agentsKimi }}</b>{{ ui.agentsKimiRest }}</p>
        </div>
      </div>
    </div>
  </section>
</template>
