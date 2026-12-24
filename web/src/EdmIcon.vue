<script setup lang="ts">
defineProps<{name:string}>();
const paths:Record<string,string>={
 verify:'M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5 M8 12l3 3 5-6',
 users:'M15 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2 M8.5 11a4 4 0 1 0 0-8 4 4 0 1 0 0 8 M16 4a4 4 0 0 1 0 7.5 M17 14a5 5 0 0 1 5 5v2',
 companies:'M3 21h18 M5 21V3h10v18 M15 9h5v12 M8 7h1 M11 7h1 M8 11h1 M11 11h1 M8 15h1 M11 15h1 M9 21v-3h2v3',
 'title-sets':'M8 4h12v13H8z M4 8v13h12 M11 10l2 2 4-5 M11 15h6',
 standards:'M3 4h18v16H3z M3 15h18 M12 15v5 M16 15v5 M7 8h5 M7 11h3',
 'title-block':'M8 3H3v5 M16 3h5v5 M21 16v5h-5 M8 21H3v-5 M6 7h12v10H6z M10 17v-5h8 M14 12v5 M10 14.5h8',
 processing:'M13 3H5v18h8 M10 3v6h7l-5-6 M17 10V7 M16 12a4.5 4.5 0 1 0 .1 0 M16 14.5V17l1.5 1 M8 13h2 M8 17h2',
 library:'M4 4h5v16H4z M9 4h4v16H9 M14 5l4-1 3.5 15-4 1z M4 8h9 M4 16h9',
 folder:'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M3 10h18',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6',
 issues:'M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9l-6 4V5a1 1 0 0 1 1-1 M12 7v4 M12 14h.01',
 updates:'M3 12a9 9 0 1 0 3-6 M3 3v6h6 M12 7v5l4 2',
 workbench:'M9 5H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-4 M9 3h6v4H9z M8 14l3 3 5-6',
 tracking:'M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h3',
 transfers:'M12 16V3 M7 8l5-5 5 5 M4 14v6h16v-6',
 import:'M4 4h16v16H4z M4 10h16 M10 4v16 M4 15h16',
 bin:'M3 6h18 M6 6l1 15h10l1-15 M9 6V3h6v3 M10 10v7 M14 10v7',
 engineering:'M12 3 2 8l10 5 10-5z M2 12l10 5 10-5 M2 16l10 5 10-5',
 collaboration:'M3 8h17l-4-4 M21 16H4l4 4',
 manufacturing:'M3 21V4h4l1 10 6-5v5l7-5v12z M7 17h2 M13 17h2',
 configuration:'M3 6h4 M11 6h10 M7 4h4v4H7z M3 12h10 M17 12h4 M13 10h4v4h-4z M3 18h4 M11 18h10 M7 16h4v4H7z',
 admin:'M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5z M8.5 12l2 2 5-5',
 audit:'M14 4H4v16h10 M8 9h4 M8 13h2 M20 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M19 16l3 3',
 backups:'M4 4h16v6H4z M4 14h16v6H4z M7 7h1 M7 17h1 M15 7h2 M15 17h2',
 operations:'M2 12h5l3-8 4 16 3-8h5',
 bell:'M18.5 9a6.5 6.5 0 0 0-13 0c0 7-2.5 7-2.5 8.5h18C21 16 18.5 16 18.5 9 M10 21c1.3 1 2.7 1 4 0',
 menu:'M3 6h18 M3 12h18 M3 18h18',
 close:'M6 6l12 12 M6 18 18 6',
 down:'M6 9l6 6 6-6',left:'M15 5l-7 7 7 7',right:'M9 5l7 7-7 7',
 plus:'M4 12h16 M12 4v16',check:'M4 12l5 5L20 6',
 eye:'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12 M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
 file:'M6 3h8l5 5v13H5V3z M14 3v6h5 M9 13h6 M9 17h4',
 list:'M4 6h1 M9 6h11 M4 12h1 M9 12h11 M4 18h1 M9 18h11',
 grid:'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z',
 columns:'M3 5h18v14H3z M9 5v14 M15 5v14',
 download:'M12 3v12 M7 10l5 5 5-5 M4 15v5h16v-5',
 star:'M12 3l3 6 6.5.8-4.7 4.8 1 6.4-5.8-3-5.8 3 1-6.4-4.7-4.8L9 9z',
 lock:'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3',
 sort:'M8 20V4L4 8 M16 4v16l4-4',
}
</script>
<template>
 <svg class="edm-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
   <path :d="paths[name]"/>
 </svg>
</template>
<style scoped>
.edm-icon{flex:0 0 auto;vertical-align:middle}
</style>
