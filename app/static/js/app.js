// Mnemo — minimal client-side JS

// Increment download counter when direct download is clicked
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('.btn-direct-dl, .btn-download').forEach(el => {
    el.addEventListener('click', () => {
      const packName = window.location.pathname.split('/').pop();
      if (packName) {
        fetch(`/api/pack/${packName}/download`, {method: 'POST'}).catch(() => {});
      }
    });
  });
});
