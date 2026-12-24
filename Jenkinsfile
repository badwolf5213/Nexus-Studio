// Portable Windows test build of Nexus Studio. Not an installer or a signed release.
// There is no trigger on purpose: a build starts only when someone presses Build.
// Setup notes: build_files/standalone/JENKINS.md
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
                // The repository also holds the large older app, so fetch one commit and only the needed folders.
                checkout([$class: 'GitSCM',
                    branches: scm.branches,
                    userRemoteConfigs: scm.userRemoteConfigs,
                    extensions: [
                        [$class: 'CloneOption', shallow: true, depth: 1, noTags: true, timeout: 30],
                        [$class: 'SparseCheckoutPaths', sparseCheckoutPaths: [
                            [path: '/*'], [path: '!/*/'],
                            [path: '/nexus_studio/'],
                            [path: '/build_files/standalone/'],
                            [path: '/build_files/nexus_studio/branding/'],
                            [path: '/licenses/'],
                            [path: '/doc/license/'],
                            [path: '/release/license/']
                        ]]
                    ]])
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
