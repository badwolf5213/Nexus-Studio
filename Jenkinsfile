// Portable Windows test build of Nexus Studio. Not an installer or a signed release.
// There is no trigger on purpose: a build starts only when someone presses Build.
// Setup notes: build_files/standalone/JENKINS.md

// The repository also holds the large older app. These are the only folders the build needs.
def neededPaths() {
    return ['/*', '!/*/', '/nexus_studio/', '/build_files/standalone/', '/build_files/nexus_studio/branding/',
        '/licenses/', '/doc/license/', '/release/license/']
}

// Downloads only the needed files, about 8 MB instead of about 1 GB. The Git plugin cannot do this itself.
// Returns false when it does not work, so the build can use the normal checkout instead.
def fetchNeededFiles() {
    def remote = scm.userRemoteConfigs[0]
    // GitHub's public SSH host key, as listed at https://api.github.com/meta
    writeFile file: '.git/nexus_known_hosts', text: 'github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n'
    writeFile file: '.git/info/sparse-checkout', text: neededPaths().join('\n') + '\n'
    def worked = false
    try {
        withCredentials([sshUserPrivateKey(credentialsId: remote.credentialsId, keyFileVariable: 'NEXUS_KEY')]) {
            withEnv(["NEXUS_URL=${remote.url}", "NEXUS_BRANCH=${scm.branches[0].name.replace('*/', '')}"]) {
                def exitCode = bat(label: 'Get only the needed files', returnStatus: true, script: '''@echo off
set "GIT_TERMINAL_PROMPT=0"
set "GIT_SSH_COMMAND=ssh -i "%NEXUS_KEY:\\=/%" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=30 -o ServerAliveInterval=30 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=.git/nexus_known_hosts"
git init -q . || exit /b 1
git remote add origin "%NEXUS_URL%" || exit /b 1
git config core.sparseCheckout true || exit /b 1
git config remote.origin.promisor true || exit /b 1
git config remote.origin.partialclonefilter blob:none || exit /b 1
git fetch --depth 1 --no-tags --filter=blob:none origin "refs/heads/%NEXUS_BRANCH%" || exit /b 1
git checkout -q -f --detach FETCH_HEAD || exit /b 1
git log -1 --oneline || exit /b 1
git count-objects -vH
exit /b 0
''')
                // A return in here would only leave this block, not the function.
                worked = (exitCode == 0)
            }
        }
    } catch (hudson.AbortException e) {
        // For example, the key is saved in Jenkins as another kind of credential.
        echo "Could not use the Git credential directly: ${e.message}"
    }
    return worked
}

pipeline {
    agent { label 'rain-windows' }
    options {
        skipDefaultCheckout()
        disableConcurrentBuilds()
        timeout(time: 60, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '10'))
    }
    parameters {
        booleanParam(name: 'SOFTWARE_GRAPHICS', defaultValue: true,
            description: 'Safe graphics: the 3D views skip the graphics card.')
    }
    environment {
        // The standalone app needs no Git LFS files.
        GIT_LFS_SKIP_SMUDGE = '1'
    }
    stages {
        stage('Get source') {
            steps {
                deleteDir()
                script {
                    if (!fetchNeededFiles()) {
                        echo 'The small download did not work. Using the normal, slower checkout.'
                        deleteDir()
                        checkout([$class: 'GitSCM',
                            branches: scm.branches,
                            userRemoteConfigs: scm.userRemoteConfigs,
                            extensions: [
                                [$class: 'CloneOption', shallow: true, depth: 1, noTags: true, timeout: 30],
                                [$class: 'SparseCheckoutPaths', sparseCheckoutPaths: neededPaths().collect { [path: it] }]
                            ]])
                    }
                }
            }
        }
        stage('Build portable') {
            steps {
                dir('portable-output') { deleteDir() }
                script {
                    def safe = params.SOFTWARE_GRAPHICS ? '-SoftwareGraphics' : ''
                    bat "powershell -NoProfile -ExecutionPolicy Bypass -File build_files\\standalone\\make-portable.ps1 -OutputRoot portable-output -BuildNumber %BUILD_NUMBER% ${safe}"
                }
            }
        }
    }
    post {
        success {
            archiveArtifacts artifacts: 'portable-output/*', fingerprint: true
        }
        cleanup {
            deleteDir()
        }
    }
}
