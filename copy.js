const fs = require('fs')
const path = require('path')

const src = path.resolve(__dirname, './dist/index.html') 
const dest = path.resolve(__dirname, './index.html') 

if (!fs.existsSync(src)) {
    console.error('copy.js: missing build artifact:', src)
    process.exit(1)
}

if (fs.existsSync(dest)) {
    fs.unlinkSync(dest)
}

fs.copyFileSync(src, dest)
fs.unlinkSync(src)

// console.warn('请检查付费插件是否启用！！！')