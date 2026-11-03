import { computed } from 'vue'
import { useLocale } from './locale.js'

import * as archmap from '../content/archmap.js'
import * as cli from '../content/cli.js'
import * as docs from '../content/docs.js'
import * as features from '../content/features.js'
import * as pages from '../content/pages.js'
import * as pipeline from '../content/pipeline.js'
import * as play from '../content/play.js'
import * as quest from '../content/quest.js'
import * as topics from '../content/topics.js'

import * as zhArchmap from '../content/zh/archmap.js'
import * as zhCli from '../content/zh/cli.js'
import * as zhDocs from '../content/zh/docs.js'
import * as zhFeatures from '../content/zh/features.js'
import * as zhPages from '../content/zh/pages.js'
import * as zhPipeline from '../content/zh/pipeline.js'
import * as zhPlay from '../content/zh/play.js'
import * as zhQuest from '../content/zh/quest.js'
import * as zhTopics from '../content/zh/topics.js'

export const CONTENT = {
  en: { archmap, cli, docs, features, pages, pipeline, play, quest, topics },
  'zh-CN': {
    archmap: zhArchmap, cli: zhCli, docs: zhDocs, features: zhFeatures, pages: zhPages,
    pipeline: zhPipeline, play: zhPlay, quest: zhQuest, topics: zhTopics,
  },
}

export function useContent() {
  const locale = useLocale()
  return computed(() => CONTENT[locale.value])
}
