const savedTheme=localStorage.getItem('dineledger-theme');if(savedTheme==='dark')document.body.classList.add('dark');
document.getElementById('themeToggle')?.addEventListener('click',()=>{document.body.classList.toggle('dark');localStorage.setItem('dineledger-theme',document.body.classList.contains('dark')?'dark':'light')});
