<script setup lang="ts">
defineOptions({name:'TitleSetGuide'})
</script>
<template>
 <details class="sheet-guide">
  <summary>操作指引 <span>DWG 布局 · 同页多栏 · 合订 PDF 拆页</span></summary>
  <div class="guide-steps">
   <section>
    <h3>检查 DWG 的所有图签</h3>
    <p>选择独立二维 DWG 和「自动定位标题栏」。逐页查看模型空间和布局名。文件版本码与图面版次分别核对。</p>
    <small>如有外部参照、三维实体或仅含视口，请另取完整的独立二维原件。</small>
   </section>
   <section>
    <h3>同一页出现多个标题栏</h3>
    <p>点「核对标题栏」，定位并选用相应栏位重读。对照整页内容和权限后保存。选错时可重新识别整页。</p>
    <small>选择主栏不裁图。多张独立图纸放在同一页时，请分别取得原件。</small>
   </section>
   <section>
    <h3>一份 PDF 按图号建档</h3>
    <p>每个物理页归入一个图号。核实图号、版本和张次，确认整套结果。封存后点「自动拆页建档」，逐组核对原页与新页。</p>
    <small>仅新收的独立静态 PDF 可拆分。原件保留，草稿仍需送审。</small>
   </section>
  </div>
 </details>
</template>
<style scoped>
.sheet-guide{border:1px solid #cfe3e1;background:#f1f8f7;border-radius:9px;margin:0 0 14px;line-height:1.65;font-size:13px;color:#2b4f58;container:guide / inline-size}
.sheet-guide summary{padding:11px 15px;font-weight:600;color:#075e55;cursor:pointer;overflow-wrap:anywhere}
.sheet-guide summary span{font-weight:400;padding-left:9px;color:#446472}
.guide-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));padding:0 13px 13px;gap:12px}
.guide-steps section{border-radius:6px;padding:13px;background:white;border:1px solid #d8e7e7}
.guide-steps h3{font-size:14px;color:#113c46;margin:0}
.guide-steps p{margin:5px 0}.guide-steps small{font-size:12px;line-height:1.6;color:#526c79}
@container guide (max-width:730px){.guide-steps{grid-template-columns:1fr}.sheet-guide summary span{display:block;padding-left:13px}}
</style>
